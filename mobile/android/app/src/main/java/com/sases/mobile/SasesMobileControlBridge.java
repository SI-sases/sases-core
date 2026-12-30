package com.sases.mobile;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.provider.Settings;
import android.util.Log;
import android.webkit.JavascriptInterface;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Map;

/**
 * 手机控制桥（本地全量模式 / HZ 远程模式共用）。
 *
 * 约束：
 *  - 与 MainActivity.NativeBridge 使用同一个 sases_mobile_control SharedPreferences。
 *  - 授权只能由用户在设置页点击触发（grantAuthorization），不自动授权。
 *  - 不自动开启无障碍、不自动授予“安装未知应用”。
 *  - 所有节点动作都委托给 SasesAccessibilityService，由其在控制开关关闭时拒绝。
 */
public class SasesMobileControlBridge {

    public static final String PREFS = "sases_mobile_control";

    private final Context context;

    public SasesMobileControlBridge(Context context) {
        this.context = context;
    }

    private SharedPreferences prefs() {
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    /** Read the authorization flag defensively; a corrupt/mistyped prefs row must not hide the UI. */
    private boolean readAuthorized() {
        try {
            Object raw = prefs().getAll().get("authorized");
            if (raw instanceof Boolean) return (Boolean) raw;
            return raw != null && "true".equalsIgnoreCase(String.valueOf(raw));
        } catch (Throwable exc) {
            Log.e("SASES_MOBILE_CONTROL", "read authorized failed: " + exc, exc);
            return false;
        }
    }

    private String deviceId() {
        try {
            String id = Settings.Secure.getString(
                    context.getContentResolver(), Settings.Secure.ANDROID_ID);
            if (id != null && !id.trim().isEmpty()) return id.trim();
        } catch (Throwable ignored) {
        }
        return "local";
    }

    private void recordHistory(String action, String result) {
        try {
            SharedPreferences p = prefs();
            JSONArray history = new JSONArray(p.getString("history", "[]"));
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
            p.edit().putString("history", trimmed.toString()).apply();
        } catch (Throwable ignored) {
        }
    }

    // ------------------------------------------------------------------
    // 授权 / 控制开关 / 白名单 / 历史
    // ------------------------------------------------------------------

    @JavascriptInterface
    public String getAuthorizationStatus() {
        JSONObject out = new JSONObject();
        try {
            boolean authorized = readAuthorized();
            Object rawStatus = prefs().getAll().get("status");
            String status = rawStatus == null ? "unauthorized" : String.valueOf(rawStatus);
            if (authorized) status = "authorized";
            out.put("available", true);
            out.put("authorized", authorized);
            out.put("status", status);
        } catch (Throwable exc) {
            Log.e("SASES_MOBILE_CONTROL", "getAuthorizationStatus failed: " + exc, exc);
            try {
                out.put("available", false);
                out.put("authorized", false);
                out.put("status", "error");
                out.put("error", String.valueOf(exc));
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    @JavascriptInterface
    public boolean grantAuthorization() {
        try {
            prefs().edit()
                    .putBoolean("authorized", true)
                    .putString("status", "authorized")
                    .apply();
            recordHistory("authorization_granted", "ok");
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    @JavascriptInterface
    public boolean revokeAuthorization() {
        try {
            prefs().edit()
                    .putBoolean("authorized", false)
                    .putString("status", "revoked")
                    .apply();
            SasesAccessibilityService.setControlEnabled(context, false);
            recordHistory("authorization_revoked", "ok");
            return true;
        } catch (Throwable ignored) {
            return false;
        }
    }

    @JavascriptInterface
    public String getControlStatus() {
        JSONObject out = new JSONObject();
        try {
            boolean enabled = SasesAccessibilityService.isControlEnabled(context);
            out.put("available", true);
            out.put("enabled", enabled);
            out.put("status", enabled ? "enabled" : "disabled");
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
        if (enabled && !prefs().getBoolean("authorized", false)) {
            recordHistory("control_enable_denied", "not_authorized");
            return false;
        }
        boolean result = SasesAccessibilityService.setControlEnabled(context, enabled);
        recordHistory(enabled ? "control_enabled" : "control_disabled", result ? "ok" : "failed");
        return result;
    }

    @JavascriptInterface
    public String getWhitelist() {
        JSONObject out = new JSONObject();
        try {
            boolean authorized = readAuthorized();
            JSONArray devices = new JSONArray();
            if (authorized) {
                JSONObject device = new JSONObject();
                device.put("id", deviceId());
                device.put("name", Build.MODEL);
                devices.put(device);
            }
            out.put("available", true);
            out.put("devices", devices);
        } catch (Throwable exc) {
            Log.e("SASES_MOBILE_CONTROL", "getWhitelist failed: " + exc, exc);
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
            out.put("available", true);
            Object rawHistory = prefs().getAll().get("history");
            out.put("history", new JSONArray(rawHistory == null ? "[]" : String.valueOf(rawHistory)));
        } catch (Throwable exc) {
            Log.e("SASES_MOBILE_CONTROL", "getControlHistory failed: " + exc, exc);
            try {
                out.put("available", false);
                out.put("history", new JSONArray());
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    @JavascriptInterface
    public void setControllerAllowlist(String json) {
        String value = json == null ? "" : json.trim();
        if (value.isEmpty() || value.equals("null")) {
            prefs().edit().remove("controller_allowlist").apply();
            return;
        }
        try {
            new JSONArray(value);
            prefs().edit().putString("controller_allowlist", value).apply();
        } catch (Throwable ignored) {
        }
    }

    // ------------------------------------------------------------------
    // 无障碍状态 / 只读 UI 快照
    // ------------------------------------------------------------------

    @JavascriptInterface
    public String getAccessibilityStatus() {
        JSONObject out = new JSONObject();
        try {
            boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(context);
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

    @JavascriptInterface
    public String getReadOnlyUiSnapshot() {
        JSONObject out = new JSONObject();
        try {
            boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(context);
            boolean connected = SasesAccessibilityService.isConnected();
            out.put("enabled", enabled);
            out.put("connected", connected);
            if (!enabled) {
                out.put("status", "not_enabled");
                out.put("nodes", new JSONArray());
                return out.toString();
            }
            if (!connected) {
                out.put("status", "not_connected");
                out.put("nodes", new JSONArray());
                return out.toString();
            }
            SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
            if (svc == null) {
                out.put("status", "not_connected");
                out.put("nodes", new JSONArray());
                return out.toString();
            }
            String snapshot = svc.dumpReadOnlyUiSnapshot();
            out.put("status", "ok");
            out.put("nodes", new JSONArray(snapshot == null ? "[]" : snapshot));
        } catch (Throwable ignored) {
            try {
                out.put("status", "error");
                out.put("nodes", new JSONArray());
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    // ------------------------------------------------------------------
    // 节点动作
    // ------------------------------------------------------------------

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
            if (!SasesAccessibilityService.isControlEnabled(context)) {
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
            Intent launch = context.getPackageManager().getLaunchIntentForPackage(pkg);
            if (launch == null) {
                out.put("ok", false);
                out.put("error_code", "E_APP_NOT_FOUND");
                out.put("error", "launchable app not found: " + pkg);
                return out.toString();
            }
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            context.startActivity(launch);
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

    // ------------------------------------------------------------------
    // 自身更新安装辅助（仅 SASES 自身更新可用）
    // ------------------------------------------------------------------

    /**
     * 查询/开启一次性安装器自动点击辅助。
     * 只有用户已授权手机控制、控制开关开启、无障碍已连接时才允许 arm。
     */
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
        if (!(context instanceof Activity)) return false;
        final Activity activity = (Activity) context;
        Intent request = SasesScreenCapture.buildRequestIntent(activity);
        Log.e("SASES_SHOT", "requestScreenshotPermission context=" + context.getClass().getName()
                + " intent=" + (request != null));
        if (request == null) return false;
        activity.runOnUiThread(() -> {
            try {
                Intent service = new Intent(activity, SasesScreenCaptureService.class);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    activity.startForegroundService(service);
                } else {
                    activity.startService(service);
                }
                Log.d("SASES_SHOT", "started capture foreground service before permission");
                activity.startActivityForResult(request, SasesScreenCapture.REQUEST_CODE);
            } catch (Throwable t) {
                Log.e("SASES_SHOT", "startActivityForResult failed", t);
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
    public String captureScreenshot() {
        JSONObject out = new JSONObject();
        try {
            if (SasesAccessibilityService.getInstance() == null) {
                out.put("ok", false);
                out.put("error_code", "E_UNAVAILABLE");
                out.put("error", "accessibility service is not connected");
                return out.toString();
            }
            if (SasesAccessibilityService.isCurrentPageSensitive()) {
                out.put("ok", false);
                out.put("error_code", "E_SENSITIVE_PAGE");
                out.put("error", "sensitive payment/bank/password page is blocked");
                return out.toString();
            }
            SasesScreenCapture capture = SasesScreenCapture.getInstance();
            if (capture == null || !capture.isAuthorized()) {
                out.put("ok", false);
                out.put("error_code", "E_SCREEN_CAPTURE_UNAUTHORIZED");
                out.put("error", "screen capture authorization is required");
                return out.toString();
            }
            String image = capture.captureBase64();
            if (image == null || image.isEmpty()) {
                out.put("ok", false);
                out.put("error_code", "E_SCREEN_CAPTURE_FAILED");
                out.put("error", "screen capture returned no image");
                return out.toString();
            }
            out.put("ok", true);
            out.put("image_base64", image);
            out.put("mime_type", "image/png");
            out.put("source", "MediaProjection");
        } catch (Throwable exc) {
            Log.e("SASES_MOBILE_CONTROL", "captureScreenshot failed: " + exc, exc);
            try {
                out.put("ok", false);
                out.put("error_code", "E_SCREEN_CAPTURE_FAILED");
                out.put("error", "screen capture failed: " + exc);
            } catch (Throwable ignored) {
            }
        }
        return out.toString();
    }

    @JavascriptInterface
    public String armInstallAssist() {
        JSONObject out = new JSONObject();
        try {
            boolean authorized = prefs().getBoolean("authorized", false);
            boolean controlEnabled = SasesAccessibilityService.isControlEnabled(context);
            boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(context);
            boolean connected = SasesAccessibilityService.isConnected();
            if (!authorized || !controlEnabled || !enabled || !connected) {
                out.put("ok", false);
                out.put("armed", false);
                out.put("error_code", "E_NOT_AUTHORIZED");
                out.put("error", "install assist requires authorized mobile control + enabled accessibility");
                return out.toString();
            }
            boolean armed = SasesAccessibilityService.armInstallAssist();
            out.put("ok", armed);
            out.put("armed", armed);
            out.put("ttl_ms", SasesAccessibilityService.INSTALL_ASSIST_TTL_MS);
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("armed", false);
                out.put("error_code", "E_ARM_ERROR");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    @JavascriptInterface
    public String getInstallAssistStatus() {
        JSONObject out = new JSONObject();
        try {
            out.put("armed", SasesAccessibilityService.isInstallAssistArmed());
            out.put("ttl_ms", SasesAccessibilityService.INSTALL_ASSIST_TTL_MS);
        } catch (Throwable ignored) {
            try {
                out.put("armed", false);
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    @JavascriptInterface
    public void disarmInstallAssist() {
        try {
            SasesAccessibilityService.disarmInstallAssist();
        } catch (Throwable ignored) {
        }
    }
}
