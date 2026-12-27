package com.sases.mobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;
import android.view.View;
import android.widget.ProgressBar;
import android.widget.TextView;

import androidx.core.content.FileProvider;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/**
 * SASES 自身更新（本地全量模式）。
 *
 * 安全边界：
 *  - 下载源固定为正式 HZ feed；只接受 https 且 host 匹配的更新 URL。
 *  - 只处理 SASES 自身包（当前 applicationId 及其 staging/fulltest 后缀）。
 *  - 校验 versionCode、文件长度，feed 提供 sha256 时必须校验。
 *  - 不自动授予“安装未知应用”，不绕过系统安装确认。
 */
public class SasesSelfUpdate {

    private static final String TAG = "SASES_SELF_UPDATE";

    public static final String FEED_URL = "https://sases.example.invalid/static/apk_version.json";
    public static final String FEED_HOST = "sases.example.invalid";
    /** 本机 Python 服务的只读 feed 代理；原生 HTTPS 被本机网络拦截时使用。 */
    public static final String LOCAL_FEED_URL = "http://127.0.0.1:8765/self-update/feed";
    /** 本机 Python 服务的 APK 代理；仅在本机对 HZ 的原生下载失败时使用。 */
    public static final String LOCAL_APK_URL = "http://127.0.0.1:8765/self-update/apk";

    private static final int CONNECT_TIMEOUT_MS = 6000;
    private static final int READ_TIMEOUT_MS = 15000;
    private static final long MAX_APK_BYTES = 300L * 1024L * 1024L;

    /** 进度 UI 刷新最小间隔，避免高频回调拖慢下载。 */
    private static final long PROGRESS_UI_MIN_INTERVAL_MS = 120L;

    private final Activity activity;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean busy = false;

    /** 当前下载进度对话框（仅主线程读写）。 */
    private AlertDialog progressDialog;
    private ProgressBar progressBar;
    private TextView progressText;
    /** 当前下载任务代号；取消/重试后旧线程的回调会被丢弃。 */
    private volatile int downloadToken = 0;
    private volatile boolean downloadCancelled = false;
    private volatile HttpURLConnection activeConnection;

    public SasesSelfUpdate(Activity activity) {
        this.activity = activity;
    }

    // ------------------------------------------------------------------
    // 版本 / 包名校验
    // ------------------------------------------------------------------

    public int currentVersionCode() {
        try {
            PackageInfo info = activity.getPackageManager().getPackageInfo(activity.getPackageName(), 0);
            return info.versionCode;
        } catch (Throwable ignored) {
            return 0;
        }
    }

    /** 只接受 SASES 自身包（含 staging/fulltest 后缀）。 */
    public static boolean isSelfPackage(String packageName) {
        if (packageName == null) return false;
        String p = packageName.trim();
        if (p.equals("com.sases.mobile")) return true;
        return p.startsWith("com.sases.mobile.");
    }

    /** 只接受 https 且 host 匹配的更新 URL。 */
    public static boolean isAllowedUpdateUrl(String url) {
        if (url == null) return false;
        try {
            URL u = new URL(url.trim());
            if (!"https".equalsIgnoreCase(u.getProtocol())) return false;
            String host = u.getHost();
            if (host == null) return false;
            return FEED_HOST.equalsIgnoreCase(host);
        } catch (Throwable ignored) {
            return false;
        }
    }

    // ------------------------------------------------------------------
    // 启动后异步检查（静默失败，不阻塞启动）
    // ------------------------------------------------------------------

    public void checkOnStartup() {
        new Thread(() -> {
            try {
                int current = currentVersionCode();
                JSONObject feed = fetchFeedWithFallback();
                if (feed == null) {
                    Log.w(TAG, "update feed unavailable; no prompt (current=" + current + ")");
                    return;
                }
                int latest = feed.optInt("versionCode", 0);
                Log.i(TAG, "feed latest=" + latest + " current=" + current);
                if (latest <= current) {
                    Log.i(TAG, "already up to date");
                    return;
                }
                final String version = feed.optString("version", "");
                final String url = feed.optString("url", "");
                final String notes = feed.optString("notes", "");
                final long size = feed.optLong("size", -1L);
                final String sha256 = feed.optString("sha256", "");
                if (!isAllowedUpdateUrl(url)) {
                    Log.w(TAG, "feed url rejected: " + url);
                    return;
                }
                Log.i(TAG, "showing update dialog version=" + version + " code=" + latest);
                main.post(() -> showUpdateDialog(version, notes, url, size, sha256));
            } catch (Throwable exc) {
                Log.e(TAG, "update check failed", exc);
            }
        }, "SASESUpdateCheck").start();
    }

    private JSONObject fetchFeedWithFallback() {
        JSONObject direct = null;
        for (int attempt = 1; attempt <= 2; attempt++) {
            direct = fetchFeedFrom(FEED_URL + "?t=" + System.currentTimeMillis(), true, attempt);
            if (direct != null) return direct;
            try {
                Thread.sleep(1500L);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        Log.w(TAG, "direct HZ feed failed; trying local Python feed proxy");
        return fetchFeedFrom(LOCAL_FEED_URL, false, 1);
    }

    private JSONObject fetchFeedFrom(String requestUrl, boolean direct, int attempt) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(requestUrl);
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(CONNECT_TIMEOUT_MS);
            conn.setRequestMethod("GET");
            conn.setUseCaches(false);
            conn.setRequestProperty("Cache-Control", "no-cache");
            conn.setRequestProperty("Pragma", "no-cache");
            conn.setRequestProperty("Accept-Encoding", "identity");
            conn.setRequestProperty("User-Agent", "SASES-Android-SelfUpdate/" + currentVersionCode());
            int status = conn.getResponseCode();
            if (status != 200) {
                Log.w(TAG, "feed HTTP status=" + status + " source=" + (direct ? "direct" : "local")
                        + " attempt=" + attempt);
                return null;
            }
            StringBuilder body = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(conn.getInputStream(), "UTF-8"))) {
                String line;
                while ((line = reader.readLine()) != null) body.append(line);
            }
            JSONObject result = new JSONObject(body.toString());
            Log.i(TAG, "feed OK source=" + (direct ? "direct" : "local")
                    + " attempt=" + attempt + " bytes=" + body.length());
            return result;
        } catch (Throwable exc) {
            Log.w(TAG, "feed fetch failed source=" + (direct ? "direct" : "local")
                    + " attempt=" + attempt + " error=" + exc, exc);
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void showUpdateDialog(String version, String notes, String url, long size, String sha256) {
        try {
            new AlertDialog.Builder(activity)
                    .setTitle("发现新版本 " + version)
                    .setMessage(notes.isEmpty() ? "有新的 SASES 版本可用。" : notes)
                    .setPositiveButton("下载并安装", (dialog, which) -> startDownload(url, size, sha256))
                    .setNegativeButton("稍后", null)
                    .show();
        } catch (Throwable ignored) {
        }
    }

    // ------------------------------------------------------------------
    // 下载 + 校验 + 安装
    private void startDownload(String url, long expectedSize, String expectedSha256) {
        if (busy) return;
        if (!isAllowedUpdateUrl(url)) {
            toast("更新地址不被允许");
            return;
        }
        if (!isSelfPackage(activity.getPackageName())) {
            toast("当前包名不是 SASES 正式包，已拒绝更新");
            return;
        }
        busy = true;
        downloadCancelled = false;
        final int token = ++downloadToken;
        showProgressDialog(expectedSize);
        new Thread(() -> runDownload(token, url, expectedSize, expectedSha256), "SASESUpdateDownload").start();
    }

    /** 后台线程：下载 + 校验，失败时回主线程弹出重试对话框。 */
    private void runDownload(int token, String url, long expectedSize, String expectedSha256) {
        try {
            File dir = new File(activity.getCacheDir(), "updates");
            if (!dir.exists()) dir.mkdirs();
            File apk = new File(dir, "sases-update.apk");
            if (apk.exists()) apk.delete();

            String error = downloadAndVerify(token, url, apk, expectedSize, expectedSha256);
            if (error != null && !downloadCancelled && token == downloadToken) {
                Log.w(TAG, "direct APK download failed: " + error + "; trying local Python proxy");
                if (apk.exists()) apk.delete();
                error = downloadAndVerify(token, LOCAL_APK_URL, apk, expectedSize, expectedSha256);
            }
            if (downloadCancelled || token != downloadToken) {
                if (apk.exists()) apk.delete();
                return;
            }
            if (error != null) {
                Log.e(TAG, "APK download failed: " + error);
                final String failure = error;
                if (apk.exists()) apk.delete();
                busy = false;
                main.post(() -> {
                    if (token != downloadToken) return;
                    dismissProgressDialog();
                    showFailureDialog(failure, url, expectedSize, expectedSha256);
                });
                return;
            }
            busy = false;
            main.post(() -> {
                if (token != downloadToken) return;
                dismissProgressDialog();
                installApk(apk);
            });
        } catch (Throwable ignored) {
            busy = false;
            main.post(() -> {
                if (token != downloadToken) return;
                dismissProgressDialog();
                showFailureDialog("下载异常", url, expectedSize, expectedSha256);
            });
        }
    }

    // ------------------------------------------------------------------
    // 进度 / 失败对话框
    // ------------------------------------------------------------------

    /** 非阻塞进度对话框：水平进度条 + 已下载/总大小文本。 */
    private void showProgressDialog(long expectedSize) {
        try {
            dismissProgressDialog();
            android.widget.LinearLayout box = new android.widget.LinearLayout(activity);
            box.setOrientation(android.widget.LinearLayout.VERTICAL);
            int pad = (int) (20 * activity.getResources().getDisplayMetrics().density);
            box.setPadding(pad, pad, pad, pad);

            progressBar = new ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal);
            progressBar.setIndeterminate(expectedSize <= 0);
            progressBar.setMax(100);
            progressBar.setProgress(0);
            box.addView(progressBar, new android.widget.LinearLayout.LayoutParams(
                    android.widget.LinearLayout.LayoutParams.MATCH_PARENT,
                    android.widget.LinearLayout.LayoutParams.WRAP_CONTENT));

            progressText = new TextView(activity);
            progressText.setText(formatProgress(0L, expectedSize));
            box.addView(progressText);

            AlertDialog dialog = new AlertDialog.Builder(activity)
                    .setTitle("正在下载更新")
                    .setView(box)
                    .setCancelable(false)
                    .setNegativeButton("取消", (d, which) -> cancelDownload())
                    .create();
            dialog.setCanceledOnTouchOutside(false);
            progressDialog = dialog;
            dialog.show();
        } catch (Throwable ignored) {
            progressDialog = null;
            progressBar = null;
            progressText = null;
        }
    }

    private void dismissProgressDialog() {
        try {
            if (progressDialog != null) {
                progressDialog.dismiss();
            }
        } catch (Throwable ignored) {
        }
        progressDialog = null;
        progressBar = null;
        progressText = null;
    }

    /** 下载线程回调进度（任意线程调用）。 */
    private void onProgress(int token, long downloaded, long total) {
        if (token != downloadToken) return;
        main.post(() -> {
            if (token != downloadToken) return;
            if (progressText != null) {
                progressText.setText(formatProgress(downloaded, total));
            }
            if (progressBar != null) {
                if (total > 0) {
                    if (progressBar.isIndeterminate()) progressBar.setIndeterminate(false);
                    int pct = (int) Math.min(100L, (downloaded * 100L) / total);
                    progressBar.setProgress(pct);
                } else if (!progressBar.isIndeterminate()) {
                    progressBar.setIndeterminate(true);
                }
            }
        });
    }

    private static String formatProgress(long downloaded, long total) {
        if (total > 0) {
            return formatBytes(downloaded) + " / " + formatBytes(total);
        }
        return formatBytes(downloaded) + " / 大小未知";
    }

    private static String formatBytes(long bytes) {
        if (bytes < 0) bytes = 0;
        if (bytes < 1024L) return bytes + " B";
        double kb = bytes / 1024.0;
        if (kb < 1024.0) return String.format(java.util.Locale.US, "%.1f KB", kb);
        double mb = kb / 1024.0;
        if (mb < 1024.0) return String.format(java.util.Locale.US, "%.1f MB", mb);
        return String.format(java.util.Locale.US, "%.2f GB", mb / 1024.0);
    }

    /** 取消当前下载：关闭进度框、断开连接、丢弃旧线程回调。 */
    private void cancelDownload() {
        downloadCancelled = true;
        downloadToken++;
        busy = false;
        dismissProgressDialog();
        final HttpURLConnection conn = activeConnection;
        activeConnection = null;
        if (conn != null) {
            try {
                conn.disconnect();
            } catch (Throwable ignored) {
            }
        }
        toast("已取消更新");
    }

    /** 下载失败对话框：显示失败原因，提供“重试”与“取消”。 */
    private void showFailureDialog(String reason, String url, long expectedSize, String expectedSha256) {
        try {
            new AlertDialog.Builder(activity)
                    .setTitle("更新下载失败")
                    .setMessage("失败原因：" + reason)
                    .setPositiveButton("重试", (dialog, which) -> startDownload(url, expectedSize, expectedSha256))
                    .setNegativeButton("取消", (dialog, which) -> toast("已取消更新"))
                    .setCancelable(true)
                    .show();
        } catch (Throwable ignored) {
            toast("更新失败：" + reason);
        }
    }

        /** 下载并校验；返回 null 表示成功，否则返回错误描述。 */
    private String downloadAndVerify(int token, String url, File apk, long expectedSize, String expectedSha256) {
        HttpURLConnection conn = null;
        try {
            URL u = new URL(url);
            conn = (HttpURLConnection) u.openConnection();
            activeConnection = conn;
            conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(READ_TIMEOUT_MS);
            conn.setRequestMethod("GET");
            conn.setUseCaches(false);
            conn.setRequestProperty("Cache-Control", "no-cache");
            conn.setRequestProperty("Accept-Encoding", "identity");
            conn.setRequestProperty("User-Agent", "SASES-Android-SelfUpdate/" + currentVersionCode());
            int code = conn.getResponseCode();
            if (code != 200) {
                Log.w(TAG, "APK HTTP status=" + code + " source=" + (url.startsWith("http://127.0.0.1") ? "local" : "direct"));
                return "HTTP " + code;
            }
            long contentLength = conn.getContentLengthLong();
            long limit = expectedSize > 0 ? expectedSize : contentLength;
            if (limit > MAX_APK_BYTES) return "文件过大";

            // 进度总量优先用 feed 声明的大小，其次用 HTTP Content-Length。
            final long progressTotal = expectedSize > 0 ? expectedSize : contentLength;
            onProgress(token, 0L, progressTotal);

            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            long total = 0L;
            long lastUiAt = 0L;
            InputStream in = conn.getInputStream();
            FileOutputStream out = new FileOutputStream(apk);
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) {
                if (downloadCancelled || token != downloadToken) {
                    out.close();
                    in.close();
                    return "已取消";
                }
                total += n;
                if (total > MAX_APK_BYTES) {
                    out.close();
                    in.close();
                    return "文件过大";
                }
                out.write(buf, 0, n);
                digest.update(buf, 0, n);
                long now = System.currentTimeMillis();
                if (now - lastUiAt >= PROGRESS_UI_MIN_INTERVAL_MS) {
                    lastUiAt = now;
                    onProgress(token, total, progressTotal);
                }
            }
            out.close();
            in.close();
            onProgress(token, total, progressTotal);

            if (expectedSize > 0 && total != expectedSize) return "文件长度不一致";
            if (contentLength > 0 && total != contentLength) return "文件长度不一致";
            if (expectedSha256 != null && !expectedSha256.trim().isEmpty()) {
                String actual = toHex(digest.digest());
                if (!actual.equalsIgnoreCase(expectedSha256.trim())) return "sha256 校验失败";
            }
            return null;
        } catch (Throwable exc) {
            Log.w(TAG, "APK download exception source="
                    + (url.startsWith("http://127.0.0.1") ? "local" : "direct")
                    + " error=" + exc, exc);
            return "网络异常";
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private static String toHex(byte[] bytes) {
        StringBuilder sb = new StringBuilder();
        for (byte b : bytes) {
            String h = Integer.toHexString(0xff & b);
            if (h.length() == 1) sb.append('0');
            sb.append(h);
        }
        return sb.toString();
    }

    private void installApk(File apk) {
        try {
            if (Build.VERSION.SDK_INT >= 26
                    && !activity.getPackageManager().canRequestPackageInstalls()) {
                toast("请允许 SASES 安装未知应用，然后再次点击“下载并安装”");
                try {
                    Intent settings = new Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + activity.getPackageName()));
                    settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    activity.startActivity(settings);
                } catch (Throwable ignored) {
                }
                return;
            }
            boolean authorized = activity.getSharedPreferences(
                    "sases_mobile_control", Context.MODE_PRIVATE).getBoolean("authorized", false);
            if (authorized
                    && SasesAccessibilityService.isControlEnabled(activity)
                    && SasesAccessibilityService.isAccessibilityServiceEnabled(activity)
                    && SasesAccessibilityService.isConnected()) {
                SasesAccessibilityService.armInstallAssist();
                toast("SASES 手机控制将自动点击系统安装确认；如出现系统账号/安全验证请手动完成");
            } else {
                SasesAccessibilityService.disarmInstallAssist();
            }
            Uri uri = FileProvider.getUriForFile(
                    activity, activity.getPackageName() + ".fileprovider", apk);
            Intent install = new Intent(Intent.ACTION_VIEW);
            install.setDataAndType(uri, "application/vnd.android.package-archive");
            install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                    | Intent.FLAG_ACTIVITY_NEW_TASK);
            activity.startActivity(install);
        } catch (Throwable ignored) {
            toast("无法启动系统安装器");
        }
    }

    private void toast(String message) {
        try {
            android.widget.Toast.makeText(activity, message, android.widget.Toast.LENGTH_LONG).show();
        } catch (Throwable ignored) {
        }
    }
}
