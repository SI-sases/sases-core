package com.sases.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.provider.Settings;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

public class SasesBackgroundService extends Service {
    private static final String SERVICE_CHANNEL = "sases_background";
    private static final String MESSAGE_CHANNEL = "sases_messages";
    private static final int SERVICE_NOTIFICATION_ID = 9001;
    private static final String TAG = "SASES_BG";
    private static final String MOBILE_CONTROL_PREFS = "sases_mobile_control";
    private static final long COMMAND_POLL_MS = 5000L;
    private static final long HEARTBEAT_MS = 30000L;
    /** Local Python HZ transport; used only when its HZ source is configured. */
    private static final String LOCAL_HZ_BRIDGE = "http://127.0.0.1:8765/hz-bridge";
    private volatile long bridgeCheckedAt = 0L;
    private volatile boolean bridgeAvailable = false;
    private volatile boolean running = true;
    private Thread worker;
    private Thread commandWorker;
    private volatile String registeredToken = "";
    private volatile long lastHeartbeat = 0L;
    private volatile boolean authIdleLogged = false;
    private static volatile boolean sCommandLoopRunning = false;
    private static volatile boolean sCommandTransportReady = false;
    private static volatile boolean sLocalRuntimeRequested = false;

    /**
     * True when the foreground service owns background command polling and has
     * proven it can reach the server. The WebView agent defers only in that case
     * and remains the fallback otherwise.
     */
    public static boolean isCommandPollingActive() {
        return sCommandLoopRunning && sCommandTransportReady;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel serviceChannel = new NotificationChannel(
                    SERVICE_CHANNEL, "SASES 后台服务", NotificationManager.IMPORTANCE_LOW);
            serviceChannel.setDescription("保持 SASES 后台消息连接");
            nm.createNotificationChannel(serviceChannel);
            NotificationChannel messageChannel = new NotificationChannel(
                    MESSAGE_CHANNEL, "SASES 消息通知", NotificationManager.IMPORTANCE_HIGH);
            messageChannel.setDescription("SASES 新消息通知");
            nm.createNotificationChannel(messageChannel);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String baseUrl = prefs.getString("base_url", "");
        if (token.isEmpty() || baseUrl.isEmpty()) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            Notification notification = buildServiceNotification();
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(SERVICE_NOTIFICATION_ID, notification,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                startForeground(SERVICE_NOTIFICATION_ID, notification);
            }
        } catch (Exception e) {
            stopSelf();
            return START_NOT_STICKY;
        }
        running = true;
        if (worker == null || !worker.isAlive()) {
            worker = new Thread(this::pollLoop, "SASESBackgroundPoll");
            worker.setDaemon(true);
            worker.start();
        }
        if (commandWorker == null || !commandWorker.isAlive()) {
            commandWorker = new Thread(this::commandLoop, "SASESBackgroundCommands");
            commandWorker.setDaemon(true);
            commandWorker.start();
        }
        if (!sLocalRuntimeRequested) {
            sLocalRuntimeRequested = true;
            new Thread(() -> {
                try {
                    if (LocalRuntime.hasHzLogin(getApplicationContext())
                            && LocalRuntime.ensureStarted(getApplicationContext())) {
                        LocalRuntime.bindFromPrefsBlocking(getApplicationContext());
                        bridgeCheckedAt = 0L;
                        Log.i(TAG, "local Python HZ bridge runtime started by background service");
                    }
                } catch (Throwable e) {
                    Log.w(TAG, "background local runtime start failed: "
                            + e.getClass().getSimpleName());
                }
            }, "SASESBackgroundLocalRuntime").start();
        }
        maybeShowAccessibilityRecoveryNotification();
        return START_STICKY;
    }

    /**
     * Android may disable the accessibility service after a package update.
     * The package-replaced receiver sets a flag; show one clear notification
     * that deep-links to the system accessibility settings. The user still
     * performs the actual system permission grant (and any vivo verification).
     */
    private void maybeShowAccessibilityRecoveryNotification() {
        try {
            SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
            if (!prefs.getBoolean("accessibility_recovery_needed", false)) return;
            boolean authorized = getSharedPreferences(MOBILE_CONTROL_PREFS, MODE_PRIVATE)
                    .getBoolean("authorized", false);
            if (!authorized || SasesAccessibilityService.isAccessibilityServiceEnabled(this)) {
                prefs.edit().putBoolean("accessibility_recovery_needed", false).apply();
                return;
            }
            Intent settings = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
            settings.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            PendingIntent pending = PendingIntent.getActivity(this, 9102, settings,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                    ? new Notification.Builder(this, MESSAGE_CHANNEL)
                    : new Notification.Builder(this);
            Notification notification = builder
                    .setSmallIcon(R.mipmap.ic_launcher)
                    .setContentTitle("SASES 更新后需要重新开启无障碍")
                    .setContentText("Android 更新会关闭无障碍服务，点击前往系统设置开启")
                    .setStyle(new Notification.BigTextStyle().bigText(
                            "SASES 已更新。Android 会关闭已有无障碍服务；如需继续远程点击，请在系统设置中重新开启 SASES 无障碍。"))
                    .setAutoCancel(true)
                    .setContentIntent(pending)
                    .build();
            NotificationManager nm = getSystemService(NotificationManager.class);
            nm.notify(9102, notification);
        } catch (Throwable e) {
            Log.w(TAG, "accessibility recovery notification failed: "
                    + e.getClass().getSimpleName());
        }
    }

    private void pollLoop() {
        while (running) {
            try {
                pollOnce();
            } catch (Exception ignored) {
            }
            try {
                pollConversations();
            } catch (Exception ignored) {
            }
            try {
                Thread.sleep(15000);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    /**
     * Prefer the embedded Python HZ transport when it is configured and up.
     * The native Java TLS path to HZ has been unstable on the current phone;
     * this keeps the same Bearer token and endpoint authorization while using
     * the already-working Python TLS + certificate validation.
     */
    private String effectiveBaseUrl(String directBaseUrl) {
        long now = System.currentTimeMillis();
        if (now - bridgeCheckedAt < 30000L) {
            return bridgeAvailable ? LOCAL_HZ_BRIDGE : directBaseUrl;
        }
        bridgeCheckedAt = now;
        bridgeAvailable = false;
        HttpURLConnection probe = null;
        try {
            probe = (HttpURLConnection) new URL("http://127.0.0.1:8765/remote-hz/status").openConnection();
            probe.setConnectTimeout(1200);
            probe.setReadTimeout(1200);
            if (probe.getResponseCode() == 200) {
                StringBuilder text = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(probe.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) text.append(line);
                }
                JSONObject status = new JSONObject(text.toString());
                bridgeAvailable = status.optBoolean("configured") && status.optBoolean("enabled");
            }
        } catch (Exception ignored) {
            bridgeAvailable = false;
        } finally {
            if (probe != null) probe.disconnect();
        }
        return bridgeAvailable ? LOCAL_HZ_BRIDGE : directBaseUrl;
    }

    private void pollOnce() throws Exception {
        SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String baseUrl = prefs.getString("base_url", "");
        if (token.isEmpty() || baseUrl.isEmpty()) return;
        baseUrl = effectiveBaseUrl(baseUrl);
        long lastId = prefs.getLong("last_id", 0);
        URL url = new URL(baseUrl.replaceAll("/+$", "") + "/agi/notifications?after=" + lastId);
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setConnectTimeout(10000);
        conn.setReadTimeout(15000);
        conn.setRequestProperty("Authorization", "Bearer " + token);
        conn.setRequestProperty("Accept", "application/json");
        if (conn.getResponseCode() != 200) return;
        StringBuilder body = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) body.append(line);
        }
        JSONObject data = new JSONObject(body.toString());
        JSONArray rows = data.optJSONArray("notifications");
        if (rows == null || rows.length() == 0) return;
        long newLast = lastId;
        JSONArray ids = new JSONArray();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row == null) continue;
            long id = row.optLong("id", 0);
            if (id <= lastId) continue;
            newLast = Math.max(newLast, id);
            ids.put(id);
            String message = row.optString("message", "");
            String source = row.optString("source", "");
            showMessageNotification(id, source, message);
        }
        if (newLast > lastId) {
            prefs.edit().putLong("last_id", newLast).apply();
            markRead(baseUrl, token, ids);
        }
    }

    private void pollConversations() throws Exception {
        SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String baseUrl = prefs.getString("base_url", "");
        if (token.isEmpty() || baseUrl.isEmpty()) return;
        baseUrl = effectiveBaseUrl(baseUrl);
        URL url = new URL(baseUrl.replaceAll("/+$", "") + "/messages/conversations?limit=50");
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setConnectTimeout(10000);
        conn.setReadTimeout(15000);
        conn.setRequestProperty("Authorization", "Bearer " + token);
        conn.setRequestProperty("Accept", "application/json");
        if (conn.getResponseCode() != 200) return;
        StringBuilder body = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) body.append(line);
        }
        JSONObject data = new JSONObject(body.toString());
        JSONArray rows = data.optJSONArray("conversations");
        if (rows == null) return;
        JSONObject previous = new JSONObject(prefs.getString("conversation_unread", "{}"));
        JSONObject next = new JSONObject();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row == null) continue;
            long id = row.optLong("id", 0);
            int unread = row.optInt("unread_count", 0);
            int before = previous.optInt(String.valueOf(id), -1);
            if (before >= 0 && unread > before) {
                String title = row.optString("title", "新消息");
                showMessageNotification(300000 + id, "消息", title + " · 新增 " + (unread - before) + " 条未读");
            }
            next.put(String.valueOf(id), unread);
        }
        prefs.edit().putString("conversation_unread", next.toString()).apply();
    }

    private void commandLoop() {
        sCommandLoopRunning = true;
        Log.i(TAG, "background command polling started");
        try {
            while (running) {
                try {
                    pollCommandsOnce();
                } catch (Exception e) {
                    sCommandTransportReady = false;
                    Log.w(TAG, "command poll failed: " + e.getClass().getSimpleName()
                            + (e.getMessage() == null ? "" : ": " + e.getMessage()));
                }
                try {
                    Thread.sleep(COMMAND_POLL_MS);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
        } finally {
            sCommandLoopRunning = false;
            Log.i(TAG, "background command polling stopped");
        }
    }

    /**
     * Poll the user's pending device commands while the app is in the background.
     * Only runs while the phone's local mobile-control authorization is still
     * enabled; execution additionally requires the local control switch and the
     * optional phone-local controller allowlist.
     */
    private void pollCommandsOnce() throws Exception {
        SharedPreferences prefs = getSharedPreferences("sases_background", MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String baseUrl = prefs.getString("base_url", "");
        if (token.isEmpty() || baseUrl.isEmpty()) return;
        baseUrl = effectiveBaseUrl(baseUrl).replaceAll("/+$", "");
        if (!isAuthorized()) {
            if (!authIdleLogged) {
                Log.i(TAG, "background command polling paused: local authorization missing");
                authIdleLogged = true;
            }
            return;
        }
        authIdleLogged = false;

        String deviceId = commandDeviceId();
        long now = System.currentTimeMillis();
        if (!token.equals(registeredToken)) {
            if (!registerCommandDevice(baseUrl, token, deviceId)) return;
            registeredToken = token;
            lastHeartbeat = now;
            sCommandTransportReady = true;
            Log.i(TAG, "device registered for background commands");
        }
        if (now - lastHeartbeat > HEARTBEAT_MS) {
            if (heartbeatCommandDevice(baseUrl, token, deviceId)) lastHeartbeat = now;
        }

        JSONObject data = httpJson("GET",
                baseUrl + "/devices/commands?target_device=" + URLEncoder.encode(deviceId, "UTF-8") + "&status=pending",
                token, null);
        if (data == null) return;
        sCommandTransportReady = true;
        JSONArray rows = data.optJSONArray("commands");
        if (rows == null) return;
        for (int i = 0; i < rows.length(); i++) {
            JSONObject command = rows.optJSONObject(i);
            if (command == null) continue;
            long id = command.optLong("id", 0);
            if (id <= 0) continue;
            if (!controllerAllowed(command)) {
                Log.i(TAG, "skip command " + id + " by controller allowlist");
                continue;
            }
            JSONObject claim = httpJson("POST",
                    baseUrl + "/devices/commands/" + id + "/claim?device_id=" + URLEncoder.encode(deviceId, "UTF-8"),
                    token, new JSONObject());
            if (claim == null || !claim.optBoolean("ok", false)) continue;

            String action = "";
            String status = "done";
            String result;
            try {
                JSONObject cmd = new JSONObject(command.optString("content", ""));
                action = cmd.optString("action", "");
                if (action.isEmpty()) throw new Exception("bad_command");
                result = executeCommand(cmd).toString();
            } catch (Exception e) {
                status = "failed";
                JSONObject error = new JSONObject();
                String message = e.getMessage();
                error.put("error", message == null || message.isEmpty() ? "command_failed" : message);
                result = error.toString();
            }
            Log.i(TAG, "command " + id + " action=" + (action.isEmpty() ? "?" : action) + " status=" + status);
            JSONObject payload = new JSONObject();
            payload.put("status", status);
            payload.put("result", result);
            httpJson("POST", baseUrl + "/devices/commands/" + id + "/result", token, payload);
        }
    }

    private boolean isAuthorized() {
        return getSharedPreferences(MOBILE_CONTROL_PREFS, MODE_PRIVATE)
                .getBoolean("authorized", false);
    }

    private String commandDeviceId() {
        try {
            String id = Settings.Secure.getString(getContentResolver(), Settings.Secure.ANDROID_ID);
            if (id != null && !id.trim().isEmpty()) return id.trim();
        } catch (Throwable ignored) {
        }
        return "local";
    }

    private boolean controllerAllowed(JSONObject command) {
        String raw = getSharedPreferences(MOBILE_CONTROL_PREFS, MODE_PRIVATE)
                .getString("controller_allowlist", null);
        if (raw == null || raw.isEmpty()) return true;
        String id = command.optString("controller_id", "");
        if (id.isEmpty()) return false;
        try {
            JSONArray list = new JSONArray(raw);
            for (int i = 0; i < list.length(); i++) {
                if (id.equals(String.valueOf(list.get(i)))) return true;
            }
            return false;
        } catch (Exception e) {
            return true;
        }
    }

    private boolean registerCommandDevice(String baseUrl, String token, String deviceId) {
        try {
            JSONObject body = new JSONObject();
            body.put("device_id", deviceId);
            body.put("name", Build.MODEL);
            body.put("device_type", "mobile");
            return httpJson("POST", baseUrl + "/devices/register", token, body) != null;
        } catch (Exception e) {
            Log.w(TAG, "device register failed: " + e.getClass().getSimpleName()
                    + (e.getMessage() == null ? "" : ": " + e.getMessage()));
            return false;
        }
    }

    private boolean heartbeatCommandDevice(String baseUrl, String token, String deviceId) {
        try {
            JSONObject body = new JSONObject();
            body.put("device_id", deviceId);
            return httpJson("POST", baseUrl + "/devices/heartbeat", token, body) != null;
        } catch (Exception e) {
            Log.w(TAG, "device heartbeat failed: " + e.getClass().getSimpleName()
                    + (e.getMessage() == null ? "" : ": " + e.getMessage()));
            return false;
        }
    }

    private JSONObject executeCommand(JSONObject cmd) throws Exception {
        String action = cmd.optString("action", "");
        if (action.equals("mobile.state") || action.equals("mobile.get_state")) {
            JSONObject out = new JSONObject();
            out.put("authorized", isAuthorized());
            out.put("control", SasesAccessibilityService.isControlEnabled(this));
            out.put("accessibility", accessibilityStatusJson());
            return out;
        }
        if (action.equals("mobile.snapshot") || action.equals("mobile.get_ui")) {
            return uiSnapshotJson();
        }

        JSONObject args = cmd.optJSONObject("args");
        if (args == null) args = cmd.optJSONObject("arguments");

        if (action.equals("mobile.tap_node") || action.equals("mobile.tap")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            return new JSONObject(svc.performTapNode(
                    actionArg(cmd, args, "viewId", "view_id"),
                    actionArg(cmd, args, "text"),
                    actionArg(cmd, args, "description", "content_description")));
        }
        if (action.equals("mobile.set_text") || action.equals("mobile.input_text")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            return new JSONObject(svc.performSetText(
                    actionArg(cmd, args, "viewId", "view_id"),
                    actionArg(cmd, args, "text"),
                    actionArg(cmd, args, "description", "content_description"),
                    actionArg(cmd, args, "value")));
        }
        if (action.equals("mobile.key")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            String key = actionArg(cmd, args, "key");
            if (!key.equals("back") && !key.equals("home") && !key.equals("recents")) {
                return errorJson("E_INVALID_PARAMS", "key must be back/home/recents");
            }
            return new JSONObject(svc.performKey(key));
        }
        if (action.equals("mobile.launch_app")) {
            requireMobileAuthorization();
            String pkg = actionArg(cmd, args, "package", "package_name");
            if (pkg.isEmpty()) return errorJson("E_INVALID_PARAMS", "package is required");
            if (SasesAccessibilityService.isSensitivePackageName(pkg)) {
                return errorJson("E_SENSITIVE_PAGE", "sensitive payment/bank app is blocked");
            }
            Intent launch = getPackageManager().getLaunchIntentForPackage(pkg);
            if (launch == null) {
                return errorJson("E_APP_NOT_FOUND", "launchable app not found: " + pkg);
            }
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(launch);
            JSONObject out = new JSONObject();
            out.put("ok", true);
            out.put("launched", pkg);
            return out;
        }
        if (action.equals("mobile.scroll_node") || action.equals("mobile.scroll")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            String direction = actionArg(cmd, args, "direction");
            if (!direction.equals("forward") && !direction.equals("backward")) {
                return errorJson("E_INVALID_PARAMS", "direction must be forward/backward");
            }
            return new JSONObject(svc.performScroll(
                    actionArg(cmd, args, "viewId", "view_id"),
                    actionArg(cmd, args, "text"),
                    actionArg(cmd, args, "description", "content_description"),
                    direction));
        }
        if (action.equals("mobile.long_press_node") || action.equals("mobile.long_press")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            return new JSONObject(svc.performLongPress(
                    actionArg(cmd, args, "viewId", "view_id"),
                    actionArg(cmd, args, "text"),
                    actionArg(cmd, args, "description", "content_description")));
        }
        if (action.equals("mobile.swipe")) {
            requireMobileAuthorization();
            SasesAccessibilityService svc = connectedAccessibilityService();
            if (svc == null) return unavailableAccessibility();
            try {
                int x1 = Integer.parseInt(actionArg(cmd, args, "x1"));
                int y1 = Integer.parseInt(actionArg(cmd, args, "y1"));
                int x2 = Integer.parseInt(actionArg(cmd, args, "x2"));
                int y2 = Integer.parseInt(actionArg(cmd, args, "y2"));
                int duration = 450;
                String rawDuration = actionArg(cmd, args, "duration", "durationMs");
                if (!rawDuration.isEmpty()) {
                    duration = Math.max(100, Math.min(Integer.parseInt(rawDuration), 3000));
                }
                return new JSONObject(svc.performSwipe(x1, y1, x2, y2, duration));
            } catch (NumberFormatException e) {
                return errorJson("E_INVALID_PARAMS", "x1/y1/x2/y2 required");
            }
        }
        throw new Exception("unsupported_action");
    }

    private void requireMobileAuthorization() throws Exception {
        if (!isAuthorized()) throw new Exception("not_authorized");
        if (!SasesAccessibilityService.isControlEnabled(this)) throw new Exception("control_disabled");
    }

    private SasesAccessibilityService connectedAccessibilityService() {
        return SasesAccessibilityService.getInstance();
    }

    private JSONObject unavailableAccessibility() throws Exception {
        JSONObject out = new JSONObject();
        out.put("ok", false);
        out.put("error_code", "E_UNAVAILABLE");
        out.put("error", "accessibility service is not connected");
        return out;
    }

    private JSONObject errorJson(String errorCode, String message) throws Exception {
        JSONObject out = new JSONObject();
        out.put("ok", false);
        out.put("error_code", errorCode);
        out.put("error", message);
        return out;
    }

    private String actionArg(JSONObject cmd, JSONObject args, String... keys) {
        for (String key : keys) {
            if (cmd.has(key) && !cmd.isNull(key)) return cmd.optString(key, "");
        }
        if (args != null) {
            for (String key : keys) {
                if (args.has(key) && !args.isNull(key)) return args.optString(key, "");
            }
        }
        return "";
    }

    private JSONObject accessibilityStatusJson() throws Exception {
        boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(this);
        boolean connected = SasesAccessibilityService.isConnected();
        JSONObject out = new JSONObject();
        out.put("enabled", enabled);
        out.put("connected", connected);
        out.put("packageName", connected ? SasesAccessibilityService.getLastPackageName() : "");
        out.put("activityName", connected ? SasesAccessibilityService.getLastActivityName() : "");
        out.put("status", !enabled ? "not_enabled" : (connected ? "connected" : "enabled_not_connected"));
        return out;
    }

    private JSONObject uiSnapshotJson() throws Exception {
        JSONObject out = new JSONObject();
        boolean enabled = SasesAccessibilityService.isAccessibilityServiceEnabled(this);
        boolean connected = SasesAccessibilityService.isConnected();
        out.put("enabled", enabled);
        out.put("connected", connected);
        if (!enabled) {
            out.put("status", "not_enabled");
            out.put("nodes", new JSONArray());
            return out;
        }
        if (!connected) {
            out.put("status", "not_connected");
            out.put("nodes", new JSONArray());
            return out;
        }
        SasesAccessibilityService svc = SasesAccessibilityService.getInstance();
        if (svc == null) {
            out.put("status", "not_connected");
            out.put("nodes", new JSONArray());
            return out;
        }
        String snapshot = svc.dumpReadOnlyUiSnapshot();
        out.put("status", "ok");
        out.put("nodes", new JSONArray(snapshot == null ? "[]" : snapshot));
        return out;
    }

    private JSONObject httpJson(String method, String url, String token, JSONObject payload) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        try {
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(15000);
            conn.setRequestMethod(method);
            conn.setRequestProperty("Authorization", "Bearer " + token);
            conn.setRequestProperty("Accept", "application/json");
            if (payload != null) {
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = conn.getOutputStream()) {
                    out.write(payload.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                try (InputStream err = conn.getErrorStream()) {
                    if (err != null) {
                        byte[] buf = new byte[1024];
                        while (err.read(buf) >= 0) {
                        }
                    }
                } catch (Exception ignored) {
                }
                throw new Exception("http_" + code);
            }
            StringBuilder body = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) body.append(line);
            }
            String text = body.toString();
            if (text.isEmpty()) return new JSONObject();
            return new JSONObject(text);
        } finally {
            conn.disconnect();
        }
    }

    private void markRead(String baseUrl, String token, JSONArray ids) {
        try {
            baseUrl = effectiveBaseUrl(baseUrl).replaceAll("/+$", "");
            URL url = new URL(baseUrl + "/agi/notifications/read");
            HttpURLConnection conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(10000);
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setRequestProperty("Authorization", "Bearer " + token);
            conn.setRequestProperty("Content-Type", "application/json");
            JSONObject payload = new JSONObject();
            payload.put("ids", ids);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(payload.toString().getBytes(StandardCharsets.UTF_8));
            }
            conn.getResponseCode();
        } catch (Exception ignored) {
        }
    }

    private Notification buildServiceNotification() {
        Intent launch = new Intent(this, MainActivity.class);
        PendingIntent pending = PendingIntent.getActivity(this, 0, launch,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, SERVICE_CHANNEL)
                : new Notification.Builder(this);
        Intent overlayIntent = new Intent(this, MainActivity.class);
        overlayIntent.putExtra("show_overlay", true);
        overlayIntent.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent overlayPending = PendingIntent.getActivity(this, 9203, overlayIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return builder
                .setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("SASES")
                .setContentText("后台消息与远程控制服务运行中")
                .setContentIntent(pending)
                .addAction(android.R.drawable.ic_menu_view, "悬浮按钮", overlayPending)
                .setOngoing(true)
                .build();
    }

    private void showMessageNotification(long id, String source, String message) {
        try {
            Intent launch = new Intent(this, MainActivity.class);
            PendingIntent pending = PendingIntent.getActivity(this, (int) id, launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                    ? new Notification.Builder(this, MESSAGE_CHANNEL)
                    : new Notification.Builder(this);
            String title = "SASES 通知";
            if (source != null && !source.isEmpty()) title = "SASES · " + source;
            Notification notification = builder
                    .setSmallIcon(R.mipmap.ic_launcher)
                    .setContentTitle(title)
                    .setContentText(message == null ? "你有一条新通知" : message)
                    .setStyle(new Notification.BigTextStyle().bigText(message == null ? "" : message))
                    .setAutoCancel(true)
                    .setContentIntent(pending)
                    .build();
            NotificationManager nm = getSystemService(NotificationManager.class);
            // Conversation notifications use 300000 + conversation_id; keep them
            // in a separate id range from AGI notification ids.
            int notificationId = (int) (id >= 300000
                    ? 700000 + (id % 100000)
                    : 2000 + (id % 100000));
            nm.notify(notificationId, notification);
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onDestroy() {
        running = false;
        if (worker != null) worker.interrupt();
        if (commandWorker != null) commandWorker.interrupt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
