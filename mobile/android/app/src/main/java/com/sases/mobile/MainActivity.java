package com.sases.mobile;

import android.Manifest;
import android.app.AlertDialog;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.provider.Settings;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

import androidx.core.content.FileProvider;

import com.getcapacitor.BridgeActivity;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

public class MainActivity extends BridgeActivity {
    private boolean pendingOverlayRequest = false;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            WebView.setWebContentsDebuggingEnabled(true);
        }
        if (getBridge() != null && getBridge().getWebView() != null) {
            getBridge().getWebView().addJavascriptInterface(new NativeBridge(), "SASESNative");
        }
        handleOverlayIntent();
        checkForUpdate();
        if (Build.VERSION.SDK_INT >= 33) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != 0) {
                requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 9002);
            } else {
                ensureNotificationsEnabled();
            }
        } else {
            ensureNotificationsEnabled();
        }
    }

    private void ensureNotificationsEnabled() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm == null || nm.areNotificationsEnabled()) return;
        new AlertDialog.Builder(this)
                .setTitle("开启 SASES 通知")
                .setMessage("后台消息通知需要在系统设置中开启 SASES 通知权限。")
                .setPositiveButton("去开启", (dialog, which) -> {
                    try {
                        Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
                        intent.putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName());
                        startActivity(intent);
                    } catch (Exception ignored) {
                    }
                })
                .setNegativeButton("稍后", null)
                .show();
    }

    private void handleOverlayIntent() {
        Intent intent = getIntent();
        if (intent == null || !intent.getBooleanExtra("show_overlay", false)) return;
        intent.removeExtra("show_overlay");
        pendingOverlayRequest = true;
        if (!Settings.canDrawOverlays(this)) {
            try {
                Intent settings = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivity(settings);
            } catch (Exception ignored) {
            }
            return;
        }
        pendingOverlayRequest = false;
        startOverlayService();
    }

    private void startOverlayService() {
        try {
            android.util.Log.i("SASES_OVERLAY", "startOverlayService requested");
            Intent service = new Intent(this, SasesFloatingOverlayService.class);
            if (Build.VERSION.SDK_INT >= 26) {
                startForegroundService(service);
            } else {
                startService(service);
            }
        } catch (Exception e) {
            android.util.Log.e("SASES_OVERLAY", "startOverlayService failed", e);
        }
    }

    @Override
    public void onBackPressed() {
        WebView web = getBridge() != null ? getBridge().getWebView() : null;
        if (web != null) {
            if (web.canGoBack()) {
                web.goBack();
                return;
            }
            web.evaluateJavascript(
                    "(function(){try{return !!(window.__sasesHandleBack&&window.__sasesHandleBack());}catch(e){return false;}})()",
                    value -> {
                        if (value == null || !value.contains("true")) {
                            dispatchSuperBack();
                        }
                    });
            return;
        }
        super.onBackPressed();
    }

    private void dispatchSuperBack() {
        super.onBackPressed();
    }

    @Override
    public void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleOverlayIntent();
    }

    @Override
    public void onResume() {
        super.onResume();
        if (pendingOverlayRequest && Settings.canDrawOverlays(this)) {
            pendingOverlayRequest = false;
            startOverlayService();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 9002 && grantResults.length > 0 && grantResults[0] != 0) {
            ensureNotificationsEnabled();
        }
    }

    private int currentVersionCode() {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
            return info.versionCode;
        } catch (Exception e) {
            return 0;
        }
    }

    private void checkForUpdate() {
        new Thread(() -> {
            try {
                URL url = new URL("http://127.0.0.1:8765/self-update/feed");
                HttpURLConnection conn = (HttpURLConnection) url.openConnection();
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(5000);
                conn.setRequestMethod("GET");
                if (conn.getResponseCode() != 200) return;
                BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"));
                StringBuilder body = new StringBuilder();
                String line;
                while ((line = reader.readLine()) != null) body.append(line);
                reader.close();
                JSONObject data = new JSONObject(body.toString());
                int latestCode = data.optInt("versionCode", 0);
                if (latestCode <= currentVersionCode()) return;
                final String version = data.optString("version", "");
                final String downloadUrl = data.optString("url", "http://127.0.0.1:8765/self-update/apk");
                final String notes = data.optString("notes", "");
                new Handler(Looper.getMainLooper()).post(() -> new AlertDialog.Builder(MainActivity.this)
                        .setTitle("发现新版本 " + version)
                        .setMessage(notes.isEmpty() ? "有新的 SASES 版本可用。" : notes)
                        .setPositiveButton("下载", (dialog, which) -> {
                            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(downloadUrl))); } catch (Exception ignored) {}
                        })
                        .setNegativeButton("稍后", null)
                        .show());
            } catch (Exception ignored) {
                // Version check is best-effort; offline launch continues.
            }
        }).start();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        android.util.Log.d("SASES_SHOT", "onActivityResult request=" + requestCode + " result=" + resultCode + " data=" + (data != null));
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == SasesScreenCapture.REQUEST_CODE) {
            boolean ok = SasesScreenCapture.getInstance().onActivityResult(this, resultCode, data);
            android.util.Log.d("SASES_SHOT", "capture onActivityResult accepted=" + ok);
        }
    }

    public class NativeBridge {
        @JavascriptInterface
        public void shareText(String text) {
            final String value = text == null ? "" : text;
            runOnUiThread(() -> {
                Intent send = new Intent(Intent.ACTION_SEND);
                send.setType("text/plain");
                send.putExtra(Intent.EXTRA_TEXT, value);
                Intent chooser = Intent.createChooser(send, "分享 SASES");
                chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(chooser);
            });
        }

        @JavascriptInterface
        public void shareFile(String name, String mime, String base64) {
            try {
                byte[] raw = Base64.decode(base64 == null ? "" : base64, Base64.DEFAULT);
                String safeName = (name == null || name.trim().isEmpty()) ? "attachment.bin" : name.trim();
                safeName = safeName.replaceAll("[^A-Za-z0-9._-]", "_");
                File dir = new File(getCacheDir(), "share");
                if (!dir.exists()) dir.mkdirs();
                File file = new File(dir, safeName);
                FileOutputStream out = new FileOutputStream(file);
                out.write(raw);
                out.close();
                String type = (mime == null || mime.trim().isEmpty()) ? "application/octet-stream" : mime;
                Uri uri = FileProvider.getUriForFile(MainActivity.this, getPackageName() + ".fileprovider", file);
                runOnUiThread(() -> {
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType(type);
                    send.putExtra(Intent.EXTRA_STREAM, uri);
                    send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    Intent chooser = Intent.createChooser(send, "分享文件");
                    chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(chooser);
                });
            } catch (Exception ignored) {
                // File share falls back to browser download when native share fails.
            }
        }

        @JavascriptInterface
        public void startBackground(String token, String baseUrl) {
            if (token == null || token.trim().isEmpty() || baseUrl == null || baseUrl.trim().isEmpty()) return;
            SharedPreferences prefs = getSharedPreferences("sases_background", Context.MODE_PRIVATE);
            prefs.edit().putString("token", token).putString("base_url", baseUrl).apply();
            Intent service = new Intent(MainActivity.this, SasesBackgroundService.class);
            runOnUiThread(() -> {
                if (Build.VERSION.SDK_INT >= 26) {
                    startForegroundService(service);
                } else {
                    startService(service);
                }
            });
            LocalRuntime.applyHz(MainActivity.this, baseUrl, token);
        }

        @JavascriptInterface
        public void stopBackground() {
            Intent service = new Intent(MainActivity.this, SasesBackgroundService.class);
            MainActivity.this.stopService(service);
            SharedPreferences prefs = getSharedPreferences("sases_background", Context.MODE_PRIVATE);
            prefs.edit().remove("token").apply();
            LocalRuntime.clearHz(MainActivity.this);
        }

        @JavascriptInterface
        public boolean isBackgroundCommandPollingActive() {
            return SasesBackgroundService.isCommandPollingActive();
        }

        @JavascriptInterface
        public boolean requestFloatingOverlay() {
            android.util.Log.i("SASES_OVERLAY", "requestFloatingOverlay can="
                    + Settings.canDrawOverlays(MainActivity.this));
            runOnUiThread(() -> android.widget.Toast.makeText(
                    MainActivity.this, "悬浮按钮请求已收到", android.widget.Toast.LENGTH_SHORT).show());
            if (Settings.canDrawOverlays(MainActivity.this)) {
                pendingOverlayRequest = false;
                startOverlayService();
                return true;
            }
            pendingOverlayRequest = true;
            try {
                Intent settings = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivity(settings);
            } catch (Exception ignored) {
            }
            return false;
        }

        @JavascriptInterface
        public boolean stopFloatingOverlay() {
            MainActivity.this.stopService(new Intent(MainActivity.this, SasesFloatingOverlayService.class));
            getSharedPreferences("sases_overlay", Context.MODE_PRIVATE)
                    .edit().putBoolean("running", false).apply();
            return true;
        }

        @JavascriptInterface
        public boolean isFloatingOverlayRunning() {
            return SasesFloatingOverlayService.isRunning();
        }

        @JavascriptInterface
        public String getFloatingOverlayStatus() {
            SharedPreferences prefs = getSharedPreferences("sases_overlay", Context.MODE_PRIVATE);
            try {
                JSONObject out = new JSONObject();
                out.put("running", SasesFloatingOverlayService.isRunning());
                out.put("started_at", prefs.getLong("started_at", 0));
                out.put("stopped_at", prefs.getLong("stopped_at", 0));
                out.put("sensitive_hidden_at", prefs.getLong("sensitive_hidden_at", 0));
                return out.toString();
            } catch (Exception e) {
                return "{}";
            }
        }

        @JavascriptInterface
        public void setControllerAllowlist(String json) {
            SharedPreferences prefs = MainActivity.this.getSharedPreferences(
                    "sases_mobile_control", Context.MODE_PRIVATE);
            String value = json == null ? "" : json.trim();
            if (value.isEmpty() || value.equals("null")) {
                prefs.edit().remove("controller_allowlist").apply();
                return;
            }
            try {
                new JSONArray(value);
                prefs.edit().putString("controller_allowlist", value).apply();
            } catch (Exception ignored) {
            }
        }

        // -----------------------------------------------------------------
        // 只读桥接（严格只读：不点击、不滑动、不输入、不自动启用无障碍）
        // -----------------------------------------------------------------

        /**
         * 只读状态：无障碍服务是否已在系统设置中启用、是否已连接、
         * 以及最近一次前台包名 / Activity 类名。
         * 未授权或未连接时如实返回空字符串，不伪造数据。
         */
        @JavascriptInterface
        public String getAccessibilityStatus() {
            JSONObject out = new JSONObject();
            try {
                boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(MainActivity.this);
                boolean connected = SasesAccessibilityService.isConnected();
                out.put("enabled", enabled);
                out.put("connected", connected);
                out.put("packageName", connected ? SasesAccessibilityService.getLastPackageName() : "");
                out.put("activityName", connected ? SasesAccessibilityService.getLastActivityName() : "");
                out.put("status", !enabled ? "not_enabled" : (connected ? "connected" : "enabled_not_connected"));
            } catch (Throwable ignored) {
                try {
                    out.put("enabled", false);
                    out.put("connected", false);
                    out.put("packageName", "");
                    out.put("activityName", "");
                    out.put("status", "error");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        /**
         * 只读 UI 快照：复用 SasesAccessibilityService.dumpReadOnlyUiSnapshot()。
         * 未启用 / 未连接时返回明确状态，不伪造节点数据。
         */
        @JavascriptInterface
        public String getReadOnlyUiSnapshot() {
            JSONObject out = new JSONObject();
            try {
                boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(MainActivity.this);
                boolean connected = SasesAccessibilityService.isConnected();
                out.put("enabled", enabled);
                out.put("connected", connected);
                if (!enabled) {
                    out.put("status", "not_enabled");
                    out.put("nodes", new org.json.JSONArray());
                    return out.toString();
                }
                if (!connected) {
                    out.put("status", "not_connected");
                    out.put("nodes", new org.json.JSONArray());
                    return out.toString();
                }
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("status", "not_connected");
                    out.put("nodes", new org.json.JSONArray());
                    return out.toString();
                }
                String snapshot = svc.dumpReadOnlyUiSnapshot();
                out.put("status", "ok");
                out.put("nodes", new org.json.JSONArray(snapshot == null ? "[]" : snapshot));
            } catch (Throwable ignored) {
                try {
                    out.put("status", "error");
                    out.put("nodes", new org.json.JSONArray());
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String getScreenshotStatus() {
            JSONObject out = new JSONObject();
            try {
                out.put("available", true);
                out.put("authorized", SasesScreenCapture.getInstance().isAuthorized());
                out.put("status", SasesScreenCapture.getInstance().isAuthorized() ? "authorized" : "not_authorized");
            } catch (Throwable ignored) {
                try {
                    out.put("available", false);
                    out.put("authorized", false);
                    out.put("status", "error");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public boolean requestScreenshotPermission() {
            Intent request = SasesScreenCapture.buildRequestIntent(MainActivity.this);
            android.util.Log.d("SASES_SHOT", "requestScreenshotPermission intent=" + (request != null));
            if (request == null) return false;
            runOnUiThread(() -> {
                try {
                    Intent service = new Intent(MainActivity.this, SasesScreenCaptureService.class);
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        startForegroundService(service);
                    } else {
                        startService(service);
                    }
                    android.util.Log.d("SASES_SHOT", "started capture foreground service before permission");
                    startActivityForResult(request, SasesScreenCapture.REQUEST_CODE);
                } catch (Throwable t) {
                    android.util.Log.e("SASES_SHOT", "startActivityForResult failed", t);
                }
            });
            return true;
        }

        @JavascriptInterface
        public String captureScreenshotBase64() {
            JSONObject out = new JSONObject();
            try {
                SasesScreenCapture capture = SasesScreenCapture.getInstance();
                String encoded = capture.captureBase64();
                out.put("authorized", capture.isAuthorized());
                if (encoded == null) {
                    out.put("ok", false);
                    out.put("error", capture.isAuthorized() ? "capture failed" : "not authorized");
                } else {
                    out.put("ok", true);
                    out.put("image_base64", encoded);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("authorized", false);
                    out.put("error", "capture error");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String getControlStatus() {
            JSONObject out = new JSONObject();
            try {
                out.put("available", true);
                out.put("enabled", SasesAccessibilityService.isControlEnabled(MainActivity.this));
                out.put("status", SasesAccessibilityService.isControlEnabled(MainActivity.this) ? "enabled" : "disabled");
            } catch (Throwable ignored) {
                try {
                    out.put("available", false);
                    out.put("enabled", false);
                    out.put("status", "error");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public boolean setControlEnabled(boolean enabled) {
            if (enabled && !mobileControlPrefs().getBoolean("authorized", false)) {
                recordMobileControlHistory("control_enable_denied", "not_authorized");
                return false;
            }
            boolean result = SasesAccessibilityService.setControlEnabled(MainActivity.this, enabled);
            recordMobileControlHistory(enabled ? "control_enabled" : "control_disabled", result ? "ok" : "failed");
            return result;
        }

        private SharedPreferences mobileControlPrefs() {
            return MainActivity.this.getSharedPreferences("sases_mobile_control", Context.MODE_PRIVATE);
        }

        private String mobileControlDeviceId() {
            try {
                String id = Settings.Secure.getString(
                        MainActivity.this.getContentResolver(), Settings.Secure.ANDROID_ID);
                if (id != null && !id.trim().isEmpty()) return id.trim();
            } catch (Throwable ignored) {
            }
            return "local";
        }

        private void recordMobileControlHistory(String action, String result) {
            try {
                SharedPreferences prefs = mobileControlPrefs();
                JSONArray history = new JSONArray(prefs.getString("history", "[]"));
                JSONObject item = new JSONObject();
                item.put("action", action);
                item.put("result", result);
                item.put("time", new SimpleDateFormat("yyyy-MM-dd HH:mm:ss").format(new Date()));
                history.put(item);
                JSONArray trimmed = new JSONArray();
                int start = Math.max(0, history.length() - 30);
                for (int i = start; i < history.length(); i++) {
                    trimmed.put(history.get(i));
                }
                prefs.edit().putString("history", trimmed.toString()).apply();
            } catch (Throwable ignored) {
            }
        }

        @JavascriptInterface
        public String getAuthorizationStatus() {
            JSONObject out = new JSONObject();
            try {
                SharedPreferences prefs = mobileControlPrefs();
                boolean authorized = prefs.getBoolean("authorized", false);
                String status = prefs.getString("status", "unauthorized");
                if (authorized) status = "authorized";
                out.put("available", true);
                out.put("authorized", authorized);
                out.put("status", status);
            } catch (Throwable ignored) {
                try {
                    out.put("available", false);
                    out.put("authorized", false);
                    out.put("status", "error");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public boolean grantAuthorization() {
            try {
                mobileControlPrefs().edit()
                        .putBoolean("authorized", true)
                        .putString("status", "authorized")
                        .apply();
                recordMobileControlHistory("authorization_granted", "ok");
                return true;
            } catch (Throwable ignored) {
                return false;
            }
        }

        @JavascriptInterface
        public boolean revokeAuthorization() {
            try {
                mobileControlPrefs().edit()
                        .putBoolean("authorized", false)
                        .putString("status", "revoked")
                        .apply();
                SasesAccessibilityService.setControlEnabled(MainActivity.this, false);
                recordMobileControlHistory("authorization_revoked", "ok");
                recordMobileControlHistory("control_disabled", "revoked");
                return true;
            } catch (Throwable ignored) {
                return false;
            }
        }

        @JavascriptInterface
        public String getWhitelist() {
            JSONObject out = new JSONObject();
            try {
                SharedPreferences prefs = mobileControlPrefs();
                boolean authorized = prefs.getBoolean("authorized", false);
                JSONArray devices = new JSONArray();
                if (authorized) {
                    JSONObject device = new JSONObject();
                    device.put("id", mobileControlDeviceId());
                    device.put("name", Build.MODEL);
                    devices.put(device);
                }
                out.put("available", true);
                out.put("devices", devices);
            } catch (Throwable ignored) {
                try {
                    out.put("available", false);
                    out.put("devices", new JSONArray());
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String getControlHistory() {
            JSONObject out = new JSONObject();
            try {
                SharedPreferences prefs = mobileControlPrefs();
                out.put("available", true);
                out.put("history", new JSONArray(prefs.getString("history", "[]")));
            } catch (Throwable ignored) {
                try {
                    out.put("available", false);
                    out.put("history", new JSONArray());
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String tapNode(String viewId, String text, String description) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performTapNode(viewId, text, description);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_CLICK_ERROR");
                    out.put("error", "tapNode failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String setTextNode(String viewId, String text, String description, String value) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performSetText(viewId, text, description, value);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_SET_TEXT_ERROR");
                    out.put("error", "setTextNode failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String keyAction(String key) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performKey(key);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_KEY_ERROR");
                    out.put("error", "keyAction failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String launchApp(String packageName) {
            JSONObject out = new JSONObject();
            try {
                if (!SasesAccessibilityService.isControlEnabled(MainActivity.this)) {
                    out.put("ok", false);
                    out.put("error_code", "E_CONTROL_DISABLED");
                    out.put("error", "mobile control is disabled");
                    return out.toString();
                }
                String pkg = packageName == null ? "" : packageName.trim();
                if (pkg.isEmpty()) {
                    out.put("ok", false);
                    out.put("error_code", "E_INVALID_PARAMS");
                    out.put("error", "package is required");
                    return out.toString();
                }
                if (SasesAccessibilityService.isSensitivePackageName(pkg)) {
                    out.put("ok", false);
                    out.put("error_code", "E_SENSITIVE_PAGE");
                    out.put("error", "sensitive payment/bank app is blocked");
                    return out.toString();
                }
                Intent launch = getPackageManager().getLaunchIntentForPackage(pkg);
                if (launch == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_APP_NOT_FOUND");
                    out.put("error", "launchable app not found: " + pkg);
                    return out.toString();
                }
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(launch);
                out.put("ok", true);
                out.put("launched", pkg);
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_LAUNCH_ERROR");
                    out.put("error", "launch app failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String scrollNode(String viewId, String text, String description, String direction) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performScroll(viewId, text, description, direction);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_SCROLL_ERROR");
                    out.put("error", "scrollNode failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String longPressNode(String viewId, String text, String description) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performLongPress(viewId, text, description);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_LONG_PRESS_ERROR");
                    out.put("error", "longPressNode failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }

        @JavascriptInterface
        public String swipe(int x1, int y1, int x2, int y2, int durationMs) {
            JSONObject out = new JSONObject();
            try {
                SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
                if (svc == null) {
                    out.put("ok", false);
                    out.put("error_code", "E_UNAVAILABLE");
                    out.put("error", "accessibility service is not connected");
                } else {
                    return svc.performSwipe(x1, y1, x2, y2, durationMs);
                }
            } catch (Throwable ignored) {
                try {
                    out.put("ok", false);
                    out.put("error_code", "E_SWIPE_ERROR");
                    out.put("error", "swipe failed");
                } catch (Throwable ignored2) {
                }
            }
            return out.toString();
        }
    }
}
