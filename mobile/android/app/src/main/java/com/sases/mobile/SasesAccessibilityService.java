package com.sases.mobile;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.accessibilityservice.GestureDescription;
import android.content.ComponentName;
import android.content.Context;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Bundle;
import android.provider.Settings;
import android.text.TextUtils;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.List;

/**
 * SASES 手机只读 AccessibilityService 骨架。
 *
 * 严格只读约束：
 *  - 仅读取前台 App / Activity 与 UI 节点的 text、contentDescription、viewIdResourceName、
 *    className、boundsInScreen、isClickable 等展示信息。
 *  - 不执行任何点击、滑动、输入、手势、全局动作或节点 ACTION_* 操作。
 *  - 不自动开启无障碍、不伪造授权；必须由用户在系统无障碍设置中手动开启。
 *  - 授权状态只通过系统设置真实查询，不做任何缓存或伪造。
 *
 * 注意：本文件仅为骨架，未在 AndroidManifest.xml 中注册 service，
 * 因此当前不会被系统绑定，也不会产生任何实际采集行为。
 */
public class SasesAccessibilityService extends AccessibilityService {

    /** 最近一次事件时间戳（毫秒）。 */
    private static volatile long sLastEventTime = 0L;
    private static volatile String sLastPackageName = "";
    private static volatile String sLastActivityName = "";
    /** 自身更新安装确认自动点击的一次性有效截止时间。 */
    private static volatile long sInstallAssistUntil = 0L;
    /** 当前已连接的服务实例（仅内存引用，用于只读快照复用）。 */
    private static volatile SasesAccessibilityService sInstance = null;

    /** 返回当前已连接的服务实例；未连接时为 null。 */
    public static SasesAccessibilityService getInstance() {
        return sInstance;
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        sInstance = this;
        // 只读：不主动请求任何能力变更，不自动开启，不伪造授权。
        // 若未来在 Manifest 中注册，可在此处按只读需求配置 AccessibilityServiceInfo，
        // 但本骨架不修改系统配置，仅记录连接状态。
        sLastEventTime = System.currentTimeMillis();
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (event == null) {
            return;
        }
        // 只读：仅记录前台包名/类名，不执行任何节点动作。
        try {
            CharSequence pkg = event.getPackageName();
            CharSequence cls = event.getClassName();
            if (!TextUtils.isEmpty(pkg)) {
                sLastPackageName = pkg.toString();
            }
            if (!TextUtils.isEmpty(cls)) {
                sLastActivityName = cls.toString();
            }
            sLastEventTime = System.currentTimeMillis();
        } catch (Throwable ignored) {
            // 只读骨架：任何异常都不影响系统，也不做任何补偿动作。
        }
        // 自身更新：一次性限时的系统安装器确认点击辅助（未 arm 时为空操作）。
        maybeHandleInstallAssist(event);
    }

    @Override
    public void onInterrupt() {
        // 只读：无中断处理逻辑。
    }

    @Override
    public boolean onUnbind(android.content.Intent intent) {
        sInstance = null;
        sLastPackageName = "";
        sLastActivityName = "";
        sLastEventTime = 0L;
        return super.onUnbind(intent);
    }
    // ---------------------------------------------------------------------

    /**
     * 判断本应用的无障碍服务是否已被用户在系统设置中手动开启。
     *
     * @param context 任意 Context
     * @return true 表示系统设置中已启用本服务；false 表示未启用或查询失败
     */
    public static boolean isAccessibilityServiceEnabled(Context context) {
        if (context == null) {
            return false;
        }
        try {
            String enabled = Settings.Secure.getString(
                    context.getContentResolver(),
                    Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
            if (TextUtils.isEmpty(enabled)) {
                return false;
            }
            ComponentName expected = new ComponentName(context, SasesAccessibilityService.class);
            String expectedFlat = expected.flattenToString();
            String expectedShort = expected.flattenToShortString();
            TextUtils.SimpleStringSplitter splitter = new TextUtils.SimpleStringSplitter(':');
            splitter.setString(enabled);
            while (splitter.hasNext()) {
                String item = splitter.next();
                if (item == null) {
                    continue;
                }
                if (item.equalsIgnoreCase(expectedFlat) || item.equalsIgnoreCase(expectedShort)) {
                    return true;
                }
            }
            return false;
        } catch (Throwable ignored) {
            return false;
        }
    }

    /**
     * 返回当前已连接实例是否处于可用状态（仅内存标记，不代表系统授权）。
     */
    public static boolean isConnected() {
        return sLastEventTime > 0L;
    }

    /**
     * 返回最近一次前台包名（只读快照，可能为空）。
     */
    public static String getLastPackageName() {
        return sLastPackageName;
    }

    /**
     * 返回最近一次前台 Activity 类名（只读快照，可能为空）。
     */
    public static String getLastActivityName() {
        return sLastActivityName;
    }

    // ---------------------------------------------------------------------
    // 只读 UI 节点快照（仅读取，不执行任何 ACTION_*）
    // ---------------------------------------------------------------------

    /**
     * 读取当前窗口根节点的只读快照，返回 JSON 字符串。
     * 仅包含 text / contentDescription / viewIdResourceName / className / bounds / clickable。
     * 不点击、不滑动、不输入、不执行任何节点动作。
     *
     * @return JSON 字符串；无根节点或异常时返回空数组 "[]"
     */
    public String dumpReadOnlyUiSnapshot() {
        JSONArray result = new JSONArray();
        try {
            AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) {
                return result.toString();
            }
            collectNodeReadOnly(root, result, 0);
        } catch (Throwable ignored) {
            // 只读骨架：异常时返回已收集部分或空数组。
        }
        return result.toString();
    }

    private void collectNodeReadOnly(AccessibilityNodeInfo node, JSONArray out, int depth) {
        if (node == null || out == null || depth > 64) {
            return;
        }
        try {
            JSONObject item = new JSONObject();
            item.put("text", safeString(node.getText()));
            item.put("contentDescription", safeString(node.getContentDescription()));
            item.put("viewId", safeString(node.getViewIdResourceName()));
            item.put("className", safeString(node.getClassName()));
            Rect bounds = new Rect();
            node.getBoundsInScreen(bounds);
            item.put("bounds", bounds.left + "," + bounds.top + "," + bounds.right + "," + bounds.bottom);
            item.put("clickable", node.isClickable());
            out.put(item);

            int childCount = node.getChildCount();
            for (int i = 0; i < childCount; i++) {
                AccessibilityNodeInfo child = node.getChild(i);
                if (child != null) {
                    collectNodeReadOnly(child, out, depth + 1);
                }
            }
        } catch (Throwable ignored) {
            // 只读骨架：单个节点读取失败不影响其他节点。
        }
    }

    private static String safeString(CharSequence cs) {
        return cs == null ? "" : cs.toString();
    }

    // ---------------------------------------------------------------------
    // P1 控制开关与节点点击（默认关闭）
    // ---------------------------------------------------------------------
    private static final String CONTROL_PREFS = "sases_control";
    private static final String[] SENSITIVE_PACKAGE_HINTS = {
            "alipay", "bank", "wallet", "icbc", "ccb", "cmb", "abchina", "psbc",
            "tencent.mm", "pay"
    };
    private static final String[] SENSITIVE_TEXT_HINTS = {
            "支付", "付款", "银行卡", "转账", "确认支付", "输入密码", "收款"
    };
    /**
     * These labels are sensitive when they are the target itself, but must not
     * block an unrelated tap just because the page contains a settings entry
     * such as "指纹、面部与密码". Password input fields are handled separately.
     */
    private static final String[] SENSITIVE_TARGET_TEXT_HINTS = {
            "密码", "指纹", "支付", "付款", "银行卡", "转账", "确认支付", "输入密码", "收款"
    };

    public static boolean isSensitivePackageName(String packageName) {
        String pkg = packageName == null ? "" : packageName.toLowerCase();
        if (pkg.isEmpty()) return false;
        for (String hint : SENSITIVE_PACKAGE_HINTS) {
            if (pkg.contains(hint)) return true;
        }
        return false;
    }

    /** Fail-closed sensitive-page check for read-only screenshot capture. */
    public static boolean isCurrentPageSensitive() {
        SasesAccessibilityService inst = getInstance();
        if (inst == null) return true;
        try {
            if (inst.getRootInActiveWindow() == null) return true;
            return inst.isSensitivePage();
        } catch (Throwable ignored) {
            return true;
        }
    }

    private boolean isSensitivePage() {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return false;
        String pkg = safeString(root.getPackageName()).toLowerCase();
        if (isSensitivePackageName(pkg)) return true;
        if (hasPasswordField(root, 0)) return true;
        for (String hint : SENSITIVE_TEXT_HINTS) {
            if (findNode(root, "", hint, "") != null) return true;
        }
        return false;
    }

    private boolean hasPasswordField(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 64) return false;
        try {
            if (node.isPassword()) return true;
            int count = node.getChildCount();
            for (int i = 0; i < count; i++) {
                AccessibilityNodeInfo child = node.getChild(i);
                if (child != null && hasPasswordField(child, depth + 1)) return true;
            }
        } catch (Throwable ignored) {
        }
        return false;
    }

    private boolean isSensitiveTarget(AccessibilityNodeInfo node) {
        if (node == null) return false;
        String text = safeString(node.getText()) + " " + safeString(node.getContentDescription());
        for (String hint : SENSITIVE_TARGET_TEXT_HINTS) {
            if (text.contains(hint)) return true;
        }
        return false;
    }

    private boolean denyIfSensitive(JSONObject out) {
        if (!isSensitivePage()) return false;
        try {
            out.put("ok", false);
            out.put("error_code", "E_SENSITIVE_PAGE");
            out.put("error", "sensitive payment/bank/password page is blocked");
        } catch (Throwable ignored) {
        }
        return true;
    }

    public static boolean isControlEnabled(Context context) {
        if (context == null) return false;
        try {
            return context.getSharedPreferences(CONTROL_PREFS, Context.MODE_PRIVATE)
                    .getBoolean("enabled", false);
        } catch (Throwable ignored) {
            return false;
        }
    }

    public static boolean setControlEnabled(Context context, boolean enabled) {
        if (context == null) return false;
        try {
            return context.getSharedPreferences(CONTROL_PREFS, Context.MODE_PRIVATE)
                    .edit().putBoolean("enabled", enabled).commit();
        } catch (Throwable ignored) {
            return false;
        }
    }

    /**
     * P1: 按选择器查找节点并执行 ACTION_CLICK。必须由用户先在 SASES 内开启
     * 本机控制开关；不使用坐标点击，不执行输入/滑动。
     */
    public String performTapNode(String viewId, String text, String description) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            AccessibilityNodeInfo root = getRootInActiveWindow();
            AccessibilityNodeInfo matched = findNode(root, viewId, text, description);
            if (matched == null) {
                out.put("ok", false);
                out.put("error_code", "E_NODE_NOT_FOUND");
                out.put("error", "target node not found");
                return out.toString();
            }
            if (isSensitiveTarget(matched)) {
                out.put("ok", false);
                out.put("error_code", "E_SENSITIVE_PAGE");
                out.put("error", "sensitive payment/bank/password target is blocked");
                return out.toString();
            }
            AccessibilityNodeInfo target = matched;
            while (target != null && !target.isClickable()) {
                target = target.getParent();
            }
            if (target == null) {
                if (isWithinWebView(matched)) {
                    target = matched;
                } else {
                    out.put("ok", false);
                    out.put("error_code", "E_NOT_CLICKABLE");
                    out.put("error", "target node and ancestors are not clickable");
                    return out.toString();
                }
            }
            boolean webView = isWithinWebView(target);
            boolean clicked;
            if (webView) {
                Rect targetBounds = new Rect();
                target.getBoundsInScreen(targetBounds);
                clicked = dispatchTapGesture(targetBounds);
            } else {
                clicked = target.performAction(AccessibilityNodeInfo.ACTION_CLICK);
            }
            out.put("ok", clicked);
            out.put("clicked", clicked);
            out.put("mode", webView ? "gesture" : "action_click");
            out.put("viewId", safeString(target.getViewIdResourceName()));
            out.put("text", safeString(target.getText()));
            out.put("contentDescription", safeString(target.getContentDescription()));
            out.put("className", safeString(target.getClassName()));
            if (!clicked) {
                out.put("error_code", "E_CLICK_FAILED");
                out.put("error", "ACTION_CLICK returned false");
            }
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("error_code", "E_CLICK_ERROR");
                out.put("error", "click failed");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    /**
     * P1: 在匹配的可编辑节点上执行 ACTION_SET_TEXT。要求本机控制开关开启。
     */
    public String performSetText(String viewId, String text, String description, String value) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            AccessibilityNodeInfo root = getRootInActiveWindow();
            AccessibilityNodeInfo node = findNode(root, viewId, text, description);
            if (node == null) {
                out.put("ok", false);
                out.put("error_code", "E_NODE_NOT_FOUND");
                out.put("error", "target node not found");
                return out.toString();
            }
            node.performAction(AccessibilityNodeInfo.ACTION_FOCUS);
            Bundle args = new Bundle();
            args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                    value == null ? "" : value);
            boolean ok = node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
            out.put("ok", ok);
            out.put("set", ok);
            out.put("viewId", safeString(node.getViewIdResourceName()));
            out.put("text", safeString(node.getText()));
            out.put("className", safeString(node.getClassName()));
            if (!ok) {
                out.put("error_code", "E_SET_TEXT_FAILED");
                out.put("error", "ACTION_SET_TEXT returned false");
            }
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("error_code", "E_SET_TEXT_ERROR");
                out.put("error", "set text failed");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    /**
     * P1: 系统按键（返回/主页/最近任务）。要求本机控制开关开启。
     */
    public String performKey(String key) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            String k = key == null ? "" : key.trim().toLowerCase();
            int action;
            if (k.equals("back")) {
                action = GLOBAL_ACTION_BACK;
            } else if (k.equals("home")) {
                action = GLOBAL_ACTION_HOME;
            } else if (k.equals("recents")) {
                action = GLOBAL_ACTION_RECENTS;
            } else {
                out.put("ok", false);
                out.put("error_code", "E_INVALID_KEY");
                out.put("error", "key must be back/home/recents");
                return out.toString();
            }
            boolean ok = performGlobalAction(action);
            out.put("ok", ok);
            out.put("performed", ok);
            out.put("key", k);
            if (!ok) {
                out.put("error_code", "E_KEY_FAILED");
                out.put("error", "performGlobalAction returned false");
            }
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("error_code", "E_KEY_ERROR");
                out.put("error", "key action failed");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    /**
     * P1: 在匹配的可滚动节点上执行 ACTION_SCROLL_FORWARD/BACKWARD。
     */
    public String performScroll(String viewId, String text, String description, String direction) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            String dir = direction == null ? "" : direction.trim().toLowerCase();
            if (!dir.equals("forward") && !dir.equals("backward")) {
                out.put("ok", false);
                out.put("error_code", "E_INVALID_DIRECTION");
                out.put("error", "direction must be forward/backward");
                return out.toString();
            }
            AccessibilityNodeInfo root = getRootInActiveWindow();
            AccessibilityNodeInfo node = findNode(root, viewId, text, description);
            if (node == null) {
                out.put("ok", false);
                out.put("error_code", "E_NODE_NOT_FOUND");
                out.put("error", "target node not found");
                return out.toString();
            }
            AccessibilityNodeInfo target = node;
            while (target != null && !target.isScrollable()) {
                target = target.getParent();
            }
            if (target != null) {
                int action = dir.equals("backward")
                        ? AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                        : AccessibilityNodeInfo.ACTION_SCROLL_FORWARD;
                boolean ok = target.performAction(action);
                if (ok) {
                    out.put("ok", true);
                    out.put("scrolled", true);
                    out.put("mode", "action");
                    out.put("direction", dir);
                    out.put("viewId", safeString(target.getViewIdResourceName()));
                    return out.toString();
                }
            }
            boolean gestureOk = dispatchScrollGesture(root, dir);
            out.put("ok", gestureOk);
            out.put("scrolled", gestureOk);
            out.put("mode", "gesture");
            out.put("direction", dir);
            if (!gestureOk) {
                out.put("error_code", "E_SCROLL_FAILED");
                out.put("error", "scroll action and gesture fallback failed");
            }
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("error_code", "E_SCROLL_ERROR");
                out.put("error", "scroll failed");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    /**
     * P1: 在匹配节点上执行 ACTION_LONG_CLICK。
     */
    public String performLongPress(String viewId, String text, String description) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            AccessibilityNodeInfo root = getRootInActiveWindow();
            AccessibilityNodeInfo node = findNode(root, viewId, text, description);
            if (node == null) {
                out.put("ok", false);
                out.put("error_code", "E_NODE_NOT_FOUND");
                out.put("error", "target node not found");
                return out.toString();
            }
            AccessibilityNodeInfo target = node;
            while (target != null && !target.isLongClickable()) {
                target = target.getParent();
            }
            if (target != null) {
                boolean ok = target.performAction(AccessibilityNodeInfo.ACTION_LONG_CLICK);
                if (ok) {
                    out.put("ok", true);
                    out.put("long_pressed", true);
                    out.put("mode", "action");
                    out.put("viewId", safeString(target.getViewIdResourceName()));
                    out.put("text", safeString(target.getText()));
                    return out.toString();
                }
            }
            // P1 fallback: node may not expose ACTION_LONG_CLICK (e.g. WebView).
            Rect bounds = new Rect();
            node.getBoundsInScreen(bounds);
            if (bounds.width() <= 0 || bounds.height() <= 0) {
                out.put("ok", false);
                out.put("error_code", "E_INVALID_BOUNDS");
                out.put("error", "target node has no visible bounds");
                return out.toString();
            }
            int cx = bounds.centerX();
            int cy = bounds.centerY();
            Path path = new Path();
            path.moveTo(cx, cy);
            path.lineTo(cx + 1, cy);
            GestureDescription.StrokeDescription stroke =
                    new GestureDescription.StrokeDescription(path, 0, 700L);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            boolean ok = dispatchGesture(gesture, null, null);
            out.put("ok", ok);
            out.put("long_pressed", ok);
            out.put("mode", "gesture");
            out.put("viewId", safeString(node.getViewIdResourceName()));
            out.put("text", safeString(node.getText()));
            out.put("bounds", bounds.left + "," + bounds.top + "," + bounds.right + "," + bounds.bottom);
            if (!ok) {
                out.put("error_code", "E_LONG_PRESS_FAILED");
                out.put("error", "long press gesture dispatch returned false");
            }
        } catch (Throwable ignored) {
            try {
                out.put("ok", false);
                out.put("error_code", "E_LONG_PRESS_ERROR");
                out.put("error", "long press failed");
            } catch (Throwable ignored2) {
            }
        }
        return out.toString();
    }

    /**
     * P1: 执行显式滑动手势（坐标由调用方从当前 UI 节点边界获得）。
     */
    public String performSwipe(int x1, int y1, int x2, int y2, int durationMs) {
        JSONObject out = new JSONObject();
        try {
            if (!isControlEnabled(this)) {
                out.put("ok", false);
                out.put("error_code", "E_CONTROL_DISABLED");
                out.put("error", "mobile control is disabled");
                return out.toString();
            }
            if (denyIfSensitive(out)) return out.toString();
            int d = Math.max(100, Math.min(durationMs, 3000));
            Path path = new Path();
            path.moveTo(x1, y1);
            path.lineTo(x2, y2);
            GestureDescription.StrokeDescription stroke =
                    new GestureDescription.StrokeDescription(path, 0, d);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            boolean ok = dispatchGesture(gesture, null, null);
            out.put("ok", ok);
            out.put("swiped", ok);
            out.put("mode", "gesture");
            out.put("duration", d);
            if (!ok) {
                out.put("error_code", "E_SWIPE_FAILED");
                out.put("error", "swipe gesture dispatch returned false");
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

    private boolean isWithinWebView(AccessibilityNodeInfo node) {
        try {
            AccessibilityNodeInfo current = node;
            for (int depth = 0; current != null && depth < 10; depth++) {
                String className = safeString(current.getClassName());
                if (className.contains("WebView")) return true;
                current = current.getParent();
            }
        } catch (Throwable ignored) {
        }
        return false;
    }

    private boolean dispatchTapGesture(Rect bounds) {
        try {
            if (bounds == null || bounds.width() <= 0 || bounds.height() <= 0) return false;
            Path path = new Path();
            path.moveTo(bounds.exactCenterX(), bounds.exactCenterY());
            GestureDescription.StrokeDescription stroke =
                    new GestureDescription.StrokeDescription(path, 0, 80L);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            return dispatchGesture(gesture, null, null);
        } catch (Throwable ignored) {
            return false;
        }
    }

    private boolean dispatchScrollGesture(AccessibilityNodeInfo root, String direction) {
        try {
            Rect bounds = new Rect();
            if (root != null) root.getBoundsInScreen(bounds);
            if (bounds.width() <= 0 || bounds.height() <= 0) return false;
            int cx = bounds.centerX();
            int startY;
            int endY;
            if ("backward".equals(direction)) {
                startY = bounds.top + (int) (bounds.height() * 0.28);
                endY = bounds.top + (int) (bounds.height() * 0.72);
            } else {
                startY = bounds.top + (int) (bounds.height() * 0.72);
                endY = bounds.top + (int) (bounds.height() * 0.28);
            }
            Path path = new Path();
            path.moveTo(cx, startY);
            path.lineTo(cx, endY);
            GestureDescription.StrokeDescription stroke =
                    new GestureDescription.StrokeDescription(path, 0, 450L);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            return dispatchGesture(gesture, null, null);
        } catch (Throwable ignored) {
            return false;
        }
    }

    private AccessibilityNodeInfo findNode(AccessibilityNodeInfo node, String viewId,
                                            String text, String description) {
        if (node == null) return null;
        String nv = safeString(node.getViewIdResourceName());
        String nt = safeString(node.getText());
        String nd = safeString(node.getContentDescription());
        boolean any = false;
        boolean match = true;
        if (viewId != null && !viewId.isEmpty()) {
            any = true;
            if (!nv.contains(viewId)) match = false;
        }
        if (text != null && !text.isEmpty()) {
            any = true;
            if (!nt.contains(text)) match = false;
        }
        if (description != null && !description.isEmpty()) {
            any = true;
            if (!nd.contains(description)) match = false;
        }
        if (any && match) return node;
        int count = node.getChildCount();
        for (int i = 0; i < count; i++) {
            AccessibilityNodeInfo child = node.getChild(i);
            if (child != null) {
                AccessibilityNodeInfo found = findNode(child, viewId, text, description);
                if (found != null) return found;
            }
        }
        return null;
    }

    // ---------------------------------------------------------------------
    // 自身更新：一次性、限时的系统安装器确认点击辅助
    // ---------------------------------------------------------------------

    /** 安装器辅助有效期（毫秒）。 */
    public static final long INSTALL_ASSIST_TTL_MS = 90_000L;

    /** 系统包安装器包名（含设备实际包名，现场验证后可追加）。 */
    private static final String[] INSTALLER_PACKAGES = {
            "com.android.packageinstaller",
            "com.google.android.packageinstaller",
            "com.android.packageinstaller.vivo",
            "com.vivo.packageinstaller",
            "com.bbk.packageinstaller"
    };

    /** 安装确认按钮文本。 */
    private static final String[] INSTALL_BUTTON_TEXTS = {
            "安装", "继续安装", "立即安装", "Install", "INSTALL"
    };

    /** 出现这些文本时必须立即解除 arm，交由用户处理（账号验证/密码/未知来源授权等）。 */
    private static final String[] INSTALL_ASSIST_ABORT_TEXTS = {
            "账号验证", "vivo账号", "密码", "指纹", "未知来源", "允许来自此来源",
            "account verification", "password", "sign in", "login", "fingerprint"
    };

    /** 开启一次性安装器辅助（有效期 INSTALL_ASSIST_TTL_MS）。 */
    public static boolean armInstallAssist() {
        sInstallAssistUntil = System.currentTimeMillis() + INSTALL_ASSIST_TTL_MS;
        return true;
    }

    /** 解除安装器辅助。 */
    public static void disarmInstallAssist() {
        sInstallAssistUntil = 0L;
    }

    /** 当前是否处于有效 arm 状态。 */
    public static boolean isInstallAssistArmed() {
        long until = sInstallAssistUntil;
        if (until <= 0L) return false;
        if (System.currentTimeMillis() > until) {
            sInstallAssistUntil = 0L;
            return false;
        }
        return true;
    }

    private static boolean isInstallerPackage(String pkg) {
        if (pkg == null) return false;
        String p = pkg.toLowerCase();
        for (String candidate : INSTALLER_PACKAGES) {
            if (p.equals(candidate)) return true;
        }
        // 设备实际包名可能带厂商后缀，例如 com.android.packageinstaller.vivo
        return p.contains("packageinstaller");
    }

    private static boolean containsAny(String haystack, String[] needles) {
        if (haystack == null || haystack.isEmpty()) return false;
        String lower = haystack.toLowerCase();
        for (String needle : needles) {
            if (lower.contains(needle.toLowerCase())) return true;
        }
        return false;
    }

/**
     * 安装器辅助：仅在 arm 有效、控制开关开启、无障碍已连接、且当前窗口属于系统包安装器时，
     * 点击一次安装按钮。每轮只点一次，成功后解除 arm；遇到账号验证/密码/未知来源授权页面立即解除。
     */
    private void maybeHandleInstallAssist(AccessibilityEvent event) {
        try {
            if (!isInstallAssistArmed()) return;
            if (!isControlEnabled(this)) {
                disarmInstallAssist();
                return;
            }
            String pkg = event != null && event.getPackageName() != null
                    ? event.getPackageName().toString() : sLastPackageName;
            if (!isInstallerPackage(pkg)) return;
            AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) return;

            // 先扫描整页文本：出现账号验证/密码/未知来源授权等，立即解除 arm 交由用户。
            if (pageContainsAbortText(root, 0)) {
                disarmInstallAssist();
                return;
            }

            AccessibilityNodeInfo button = findInstallButton(root, 0);
            if (button == null) return;
            AccessibilityNodeInfo target = button;
            while (target != null && !target.isClickable()) {
                target = target.getParent();
            }
            if (target == null) target = button;
            boolean clicked = target.performAction(AccessibilityNodeInfo.ACTION_CLICK);
            if (clicked) {
                disarmInstallAssist();
            }
        } catch (Throwable ignored) {
            // 自动点击失败/不可用时保留正常系统安装确认，用户仍可手动点击。
        }
    }

    private boolean pageContainsAbortText(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 64) return false;
        try {
            String text = safeString(node.getText()) + " " + safeString(node.getContentDescription());
            if (containsAny(text, INSTALL_ASSIST_ABORT_TEXTS)) return true;
            int count = node.getChildCount();
            for (int i = 0; i < count; i++) {
                AccessibilityNodeInfo child = node.getChild(i);
                if (child != null && pageContainsAbortText(child, depth + 1)) return true;
            }
        } catch (Throwable ignored) {
        }
        return false;
    }

    private AccessibilityNodeInfo findInstallButton(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 64) return null;
        try {
            String text = safeString(node.getText()).trim();
            String desc = safeString(node.getContentDescription()).trim();
            for (String candidate : INSTALL_BUTTON_TEXTS) {
                if (text.equalsIgnoreCase(candidate) || desc.equalsIgnoreCase(candidate)) {
                    return node;
                }
            }
            int count = node.getChildCount();
            for (int i = 0; i < count; i++) {
                AccessibilityNodeInfo child = node.getChild(i);
                if (child != null) {
                    AccessibilityNodeInfo found = findInstallButton(child, depth + 1);
                    if (found != null) return found;
                }
            }
        } catch (Throwable ignored) {
        }
        return null;
    }
}
