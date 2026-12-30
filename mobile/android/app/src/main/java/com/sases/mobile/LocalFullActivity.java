package com.sases.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;
import org.json.JSONObject;

/**
 * Secondary entry point for the full local SASES runtime. The final official
 * app will choose its primary UI after the migration pieces are wired.
 */
public class LocalFullActivity extends Activity {
    private static final String TAG = "SASES_LOCAL_FULL";
    private static final String BOOT_URL = "http://127.0.0.1:8765/static/app.html";
    private TextView status;
    private SasesSelfUpdate selfUpdate;
    private WebView webView;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        selfUpdate = new SasesSelfUpdate(this);
        if (Build.VERSION.SDK_INT >= 33
                && LocalRuntime.hasHzLogin(this)
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != 0) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 9101);
        }
        status = new TextView(this);
        status.setTextSize(15);
        status.setPadding(36, 48, 36, 36);
        status.setText("正在启动本地 SASES 运行时...");
        setContentView(status);

        new Thread(() -> {
            boolean ok = LocalRuntime.ensureStarted(LocalFullActivity.this);
            if (ok) LocalRuntime.bindFromPrefsBlocking(LocalFullActivity.this);
            runOnUiThread(() -> {
                if (ok) {
                    LocalRuntime.startBackgroundServiceIfConfigured(LocalFullActivity.this);
                    showWebView();
                    // 自身更新检查：异步、静默失败，不阻塞启动。
                    selfUpdate.checkOnStartup();
                    maybePromptAccessibilityRecovery();
                } else {
                    status.setText("本地 SASES 启动失败");
                }
            });
        }, "SASESLocalBoot").start();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == SasesScreenCapture.REQUEST_CODE) {
            Log.e("SASES_SHOT", "LOCALFULL_ONRESULT request=" + requestCode
                    + " result=" + resultCode + " data=" + (data != null));
            SasesScreenCapture.getInstance().onActivityResult(this, resultCode, data);
        }
    }

    private void maybePromptAccessibilityRecovery() {
        try {
            SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
            boolean authorized = getSharedPreferences("sases_mobile_control", MODE_PRIVATE)
                    .getBoolean("authorized", false);
            if (!authorized) return;
            int version = selfUpdate.currentVersionCode();
            boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(this);
            if (enabled) {
                prefs.edit().putInt("accessibility_prompt_version", version)
                        .putBoolean("accessibility_recovery_needed", false).apply();
                return;
            }
            if (prefs.getInt("accessibility_prompt_version", 0) == version) return;
            prefs.edit().putInt("accessibility_prompt_version", version).apply();
            new AlertDialog.Builder(this)
                    .setTitle("需要重新开启无障碍")
                    .setMessage("SASES 更新后，Android 会关闭已有的无障碍服务。开启后远程点击才可使用；如系统要求安全验证，请按系统提示完成。")
                    .setPositiveButton("去开启", (dialog, which) -> {
                        try {
                            startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
                        } catch (Throwable ignored) {
                        }
                    })
                    .setNegativeButton("稍后", null)
                    .show();
        } catch (Throwable ignored) {
        }
    }

    private void showWebView() {
        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            WebView.setWebContentsDebuggingEnabled(true);
        }
        webView.addJavascriptInterface(new NativeBridge(), "SASESNative");
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                Log.i(TAG, "CONSOLE " + message.message() + " @ " + message.lineNumber());
                return true;
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                Log.i(TAG, "PAGE_FINISHED " + url);
                view.postDelayed(() -> view.evaluateJavascript(
                        "(function(){return JSON.stringify({native:typeof window.SASESNative,"
                        + "toggle:typeof window.__sasesToggleFloating,"
                        + "scripts:Array.from(document.scripts).map(function(s){return s.src;})"
                        + ".filter(function(s){return s.indexOf('app.min')>=0;})});})()",
                        value -> Log.i(TAG, "BRIDGE_STATE " + value)), 1500);
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                Log.i(TAG, "PAGE_STARTED " + url);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                Log.e(TAG, "WEB_ERROR " + request.getUrl() + " " + error.getDescription());
            }
        });
        setContentView(webView);
        webView.loadUrl(BOOT_URL);
    }

    @Override
    public void onBackPressed() {
        if (webView != null) {
            if (webView.canGoBack()) {
                webView.goBack();
                return;
            }
            webView.evaluateJavascript(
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

    public class NativeBridge extends SasesMobileControlBridge {
        public NativeBridge() {
            super(LocalFullActivity.this);
        }

        @JavascriptInterface
        public String encryptLocalSecret(String value) {
            return SecureStore.encrypt(value);
        }

        @JavascriptInterface
        public String decryptLocalSecret(String value) {
            return SecureStore.decrypt(value);
        }

        @JavascriptInterface
        public void openRemoteMode() {
            runOnUiThread(() -> {
                Intent remote = new Intent(LocalFullActivity.this, MainActivity.class);
                remote.addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
                startActivity(remote);
            });
        }

        @JavascriptInterface
        public boolean requestFloatingOverlay() {
            Log.i("SASES_OVERLAY", "LocalFull requestFloatingOverlay can="
                    + Settings.canDrawOverlays(LocalFullActivity.this));
            runOnUiThread(() -> android.widget.Toast.makeText(
                    LocalFullActivity.this, "悬浮按钮请求已收到", android.widget.Toast.LENGTH_SHORT).show());
            if (Settings.canDrawOverlays(LocalFullActivity.this)) {
                try {
                    Intent service = new Intent(LocalFullActivity.this, SasesFloatingOverlayService.class);
                    if (Build.VERSION.SDK_INT >= 26) startForegroundService(service);
                    else startService(service);
                    return true;
                } catch (Exception e) {
                    Log.e("SASES_OVERLAY", "LocalFull startOverlayService failed", e);
                    return false;
                }
            }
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
            LocalFullActivity.this.stopService(new Intent(
                    LocalFullActivity.this, SasesFloatingOverlayService.class));
            getSharedPreferences("sases_overlay", MODE_PRIVATE)
                    .edit().putBoolean("running", false).apply();
            return true;
        }

        @JavascriptInterface
        public boolean isFloatingOverlayRunning() {
            return SasesFloatingOverlayService.isRunning();
        }

        @JavascriptInterface
        public String getFloatingOverlayStatus() {
            SharedPreferences prefs = getSharedPreferences("sases_overlay", MODE_PRIVATE);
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
        public void stopBackground() {
            Intent service = new Intent(LocalFullActivity.this, SasesBackgroundService.class);
            LocalFullActivity.this.stopService(service);
            SharedPreferences prefs = LocalFullActivity.this.getSharedPreferences(
                    "sases_background", MODE_PRIVATE);
            prefs.edit().remove("token").apply();
            LocalRuntime.clearHz(LocalFullActivity.this);
        }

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

        /** 手动触发自身更新检查（网页设置页可调用）。 */
        @JavascriptInterface
        public void checkSelfUpdate() {
            runOnUiThread(() -> selfUpdate.checkOnStartup());
        }

        @Override
        @JavascriptInterface
        public String getAuthorizationStatus() { return super.getAuthorizationStatus(); }

        @Override
        @JavascriptInterface
        public boolean grantAuthorization() { return super.grantAuthorization(); }

        @Override
        @JavascriptInterface
        public boolean revokeAuthorization() { return super.revokeAuthorization(); }

        @Override
        @JavascriptInterface
        public String getControlStatus() { return super.getControlStatus(); }

        @Override
        @JavascriptInterface
        public boolean setControlEnabled(boolean enabled) { return super.setControlEnabled(enabled); }

        @Override
        @JavascriptInterface
        public String getWhitelist() { return super.getWhitelist(); }

        @Override
        @JavascriptInterface
        public String getControlHistory() { return super.getControlHistory(); }

        @Override
        @JavascriptInterface
        public void setControllerAllowlist(String json) { super.setControllerAllowlist(json); }

        @Override
        @JavascriptInterface
        public String getAccessibilityStatus() { return super.getAccessibilityStatus(); }

        @Override
        @JavascriptInterface
        public String getReadOnlyUiSnapshot() { return super.getReadOnlyUiSnapshot(); }

        @Override
        @JavascriptInterface
        public String tapNode(String viewId, String text, String description) {
            return super.tapNode(viewId, text, description);
        }

        @Override
        @JavascriptInterface
        public String setTextNode(String viewId, String text, String description, String value) {
            return super.setTextNode(viewId, text, description, value);
        }

        @Override
        @JavascriptInterface
        public String keyAction(String key) { return super.keyAction(key); }

        @Override
        @JavascriptInterface
        public String launchApp(String packageName) { return super.launchApp(packageName); }

        @Override
        @JavascriptInterface
        public String scrollNode(String viewId, String text, String description, String direction) {
            return super.scrollNode(viewId, text, description, direction);
        }

        @Override
        @JavascriptInterface
        public String longPressNode(String viewId, String text, String description) {
            return super.longPressNode(viewId, text, description);
        }

        @Override
        @JavascriptInterface
        public String swipe(int x1, int y1, int x2, int y2, int durationMs) {
            return super.swipe(x1, y1, x2, y2, durationMs);
        }

        @Override
        @JavascriptInterface
        public String armInstallAssist() { return super.armInstallAssist(); }

        @Override
        @JavascriptInterface
        public String getInstallAssistStatus() { return super.getInstallAssistStatus(); }

        @Override
        @JavascriptInterface
        public void disarmInstallAssist() { super.disarmInstallAssist(); }
    }
}
