package com.sases.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.provider.Settings;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * P1-2 first slice: explicit system overlay permission + foreground floating
 * control. The user grants SYSTEM_ALERT_WINDOW in system settings first; this
 * service never grants or bypasses it. The floating control only opens SASES
 * or stops itself; it does not execute input/sensitive actions.
 */
public class SasesFloatingOverlayService extends Service {
    private static final String TAG = "SASES_OVERLAY";
    private static volatile boolean sRunning = false;

    public static boolean isRunning() {
        return sRunning;
    }

    private static final String CHANNEL = "sases_floating_overlay";
    private static final int NOTIF_ID = 9301;
    public static final String ACTION_STOP = "com.sases.mobile.STOP_FLOATING_OVERLAY";

    private WindowManager windowManager;
    private View overlayView;
    private LinearLayout overlayMenu;
    private boolean menuExpanded = false;
    private WindowManager.LayoutParams overlayParams;
    private View miniChatView;
    private WebView miniChatWebView;
    private Handler visibilityHandler;
    private final Runnable visibilityCheck = new Runnable() {
        @Override
        public void run() {
            try {
                if (overlayView == null) return;
                String pkg = SasesAccessibilityService.getLastPackageName();
                boolean sensitive = pkg != null
                        && SasesAccessibilityService.isSensitivePackageName(pkg);
                int want = sensitive ? View.GONE : View.VISIBLE;
                if (overlayView.getVisibility() != want) {
                    overlayView.setVisibility(want);
                    SharedPreferences prefs = getSharedPreferences("sases_overlay", MODE_PRIVATE);
                    if (sensitive) {
                        prefs.edit().putLong("sensitive_hidden_at", System.currentTimeMillis()).apply();
                        if (menuExpanded) toggleOverlayMenu();
                    } else {
                        prefs.edit().remove("sensitive_hidden_at").apply();
                    }
                }
                if (miniChatView != null && miniChatView.getVisibility() != want) {
                    miniChatView.setVisibility(want);
                }
            } catch (Throwable ignored) {
            }
            if (visibilityHandler != null) {
                visibilityHandler.postDelayed(this, 800);
            }
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        Log.i(TAG, "service onCreate can=" + Settings.canDrawOverlays(this));
        if (!Settings.canDrawOverlays(this)) {
            stopSelf();
            return;
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL, "SASES 悬浮按钮", NotificationManager.IMPORTANCE_LOW);
            nm.createNotificationChannel(channel);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Log.i(TAG, "service onStartCommand");
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!Settings.canDrawOverlays(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIF_ID, buildNotification(),
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                startForeground(NOTIF_ID, buildNotification());
            }
        } catch (Exception e) {
            Log.e(TAG, "startForeground failed", e);
            stopSelf();
            return START_NOT_STICKY;
        }
        showOverlay();
        return START_STICKY;
    }

    private Notification buildNotification() {
        Intent launch = new Intent(this, MainActivity.class);
        PendingIntent pending = PendingIntent.getActivity(this, 9301, launch,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent stop = new Intent(this, SasesFloatingOverlayService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(this, 9302, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CHANNEL)
                : new Notification.Builder(this);
        return builder.setSmallIcon(R.mipmap.ic_launcher)
                .setContentTitle("SASES 悬浮按钮")
                .setContentText("点 SASES 打开，× 关闭")
                .setContentIntent(pending)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "关闭", stopPending)
                .setOngoing(true)
                .build();
    }

    private void showOverlay() {
        if (overlayView != null) return;
        windowManager = (WindowManager) getSystemService(Context.WINDOW_SERVICE);
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackgroundColor(0x00000000);
        row.setPadding(10, 10, 10, 10);

        ImageView open = new ImageView(this);
        open.setImageResource(R.mipmap.ic_launcher);
        int iconSize = (int) (40 * getResources().getDisplayMetrics().density);
        open.setLayoutParams(new LinearLayout.LayoutParams(iconSize, iconSize));
        open.setContentDescription("SASES");
        open.setOnClickListener(v -> toggleOverlayMenu());

        overlayMenu = new LinearLayout(this);
        overlayMenu.setOrientation(LinearLayout.HORIZONTAL);
        overlayMenu.setGravity(Gravity.CENTER_VERTICAL);
        overlayMenu.setPadding(14, 4, 8, 4);
        overlayMenu.setVisibility(View.GONE);
        TextView mini = new TextView(this);
        mini.setText("小窗");
        mini.setTextColor(0xFFFFFFFF);
        mini.setTextSize(13);
        mini.setPadding(0, 0, 18, 0);
        mini.setOnClickListener(v -> {
            toggleOverlayMenu();
            showMiniChat();
        });
        TextView launch = new TextView(this);
        launch.setText("打开");
        launch.setTextColor(0xFFFFFFFF);
        launch.setTextSize(13);
        launch.setPadding(0, 0, 18, 0);
        launch.setOnClickListener(v -> {
            // 打开时先收起菜单，保持悬浮按钮为隐藏态。
            toggleOverlayMenu();
            Intent intent = new Intent(this, LocalFullActivity.class);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            startActivity(intent);
        });
        TextView close = new TextView(this);
        close.setText("×");
        close.setTextColor(0xFFFFFFFF);
        close.setTextSize(18);
        close.setOnClickListener(v -> stopSelf());
        overlayMenu.addView(mini);
        overlayMenu.addView(launch);
        overlayMenu.addView(close);
        row.addView(open);
        row.addView(overlayMenu);

        open.setOnTouchListener(new View.OnTouchListener() {
            private float downX;
            private float downY;
            private int startX;
            private int startY;
            private boolean moved;
            private final int slop = ViewConfiguration.get(SasesFloatingOverlayService.this)
                    .getScaledTouchSlop();

            @Override
            public boolean onTouch(View v, MotionEvent event) {
                if (overlayParams == null) return false;
                switch (event.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        downX = event.getRawX();
                        downY = event.getRawY();
                        startX = overlayParams.x;
                        startY = overlayParams.y;
                        moved = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        float dx = event.getRawX() - downX;
                        float dy = event.getRawY() - downY;
                        if (Math.abs(dx) > slop || Math.abs(dy) > slop) moved = true;
                        if (moved) {
                            int screenW = getResources().getDisplayMetrics().widthPixels;
                            int screenH = getResources().getDisplayMetrics().heightPixels;
                            overlayParams.x = Math.max(0, Math.min(screenW - iconSize,
                                    startX + (int) dx));
                            overlayParams.y = Math.max(0, Math.min(screenH - iconSize,
                                    startY + (int) dy));
                            windowManager.updateViewLayout(overlayView, overlayParams);
                        }
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (!moved) {
                            v.performClick();
                        } else {
                            getSharedPreferences("sases_overlay", MODE_PRIVATE).edit()
                                    .putInt("x", overlayParams.x)
                                    .putInt("y", overlayParams.y).apply();
                        }
                        return true;
                    default:
                        return true;
                }
            }
        });

        int type = Build.VERSION.SDK_INT >= 26
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
        overlayParams = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        overlayParams.gravity = Gravity.TOP | Gravity.START;
        SharedPreferences posPrefs = getSharedPreferences("sases_overlay", MODE_PRIVATE);
        int screenW = getResources().getDisplayMetrics().widthPixels;
        int screenH = getResources().getDisplayMetrics().heightPixels;
        overlayParams.x = Math.max(0, Math.min(screenW - iconSize, posPrefs.getInt("x", 16)));
        overlayParams.y = Math.max(0, Math.min(screenH - iconSize, posPrefs.getInt("y", 240)));
        windowManager.addView(row, overlayParams);
        overlayView = row;
        sRunning = true;
        visibilityHandler = new Handler(Looper.getMainLooper());
        visibilityHandler.post(visibilityCheck);

        SharedPreferences prefs = getSharedPreferences("sases_overlay", MODE_PRIVATE);
        prefs.edit().putBoolean("running", true)
                .putLong("started_at", System.currentTimeMillis()).apply();
    }

    private void toggleOverlayMenu() {
        if (overlayMenu == null) return;
        menuExpanded = !menuExpanded;
        overlayMenu.setVisibility(menuExpanded ? View.VISIBLE : View.GONE);
        if (overlayView instanceof LinearLayout) {
            ((LinearLayout) overlayView).setBackgroundColor(
                    menuExpanded ? 0xCC111827 : 0x00000000);
        }
    }

    private void showMiniChat() {
        try {
            if (miniChatView != null) {
                miniChatView.setVisibility(View.VISIBLE);
                if (miniChatWebView != null) miniChatWebView.requestFocus();
                return;
            }
            if (windowManager == null) {
                windowManager = (WindowManager) getSystemService(Context.WINDOW_SERVICE);
            }
            if (windowManager == null || !Settings.canDrawOverlays(this)) return;
            float density = getResources().getDisplayMetrics().density;
            int screenW = getResources().getDisplayMetrics().widthPixels;
            int screenH = getResources().getDisplayMetrics().heightPixels;
            int width = Math.min((int) (screenW * 0.92f), (int) (460 * density));
            // Keep the mini window in the upper part of the screen so the IME
            // does not cover the chat input (overlay windows do not reliably
            // resize for the keyboard).
            int height = Math.min((int) (screenH * 0.52f), (int) (600 * density));

            FrameLayout frame = new FrameLayout(this);
            frame.setBackgroundColor(0xFFFFFFFF);
            LinearLayout root = new LinearLayout(this);
            root.setOrientation(LinearLayout.VERTICAL);
            LinearLayout header = new LinearLayout(this);
            header.setOrientation(LinearLayout.HORIZONTAL);
            header.setGravity(Gravity.CENTER_VERTICAL);
            header.setBackgroundColor(0xFFFFFFFF);
            header.setPadding((int) (12 * density), 0, (int) (10 * density), 0);
            TextView title = new TextView(this);
            title.setText("SASES");
            title.setTextColor(0xFF111827);
            title.setTextSize(14);
            title.setLayoutParams(new LinearLayout.LayoutParams(0, -1, 1f));
            TextView close = new TextView(this);
            close.setText("×");
            close.setTextColor(0xFF111827);
            close.setTextSize(20);
            close.setPadding((int) (12 * density), 0, (int) (6 * density), 0);
            close.setOnClickListener(v -> hideMiniChat());
            header.addView(title);
            header.addView(close);
            root.addView(header, new LinearLayout.LayoutParams(-1, (int) (42 * density)));

            WebView web = new WebView(this);
            web.setBackgroundColor(0xFFFFFFFF);
            web.getSettings().setJavaScriptEnabled(true);
            web.getSettings().setDomStorageEnabled(true);
            web.getSettings().setDatabaseEnabled(true);
            web.setWebViewClient(new WebViewClient());
            web.loadUrl("http://127.0.0.1:8765/static/app.html?mini=1");
            root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1f));
            frame.addView(root, new FrameLayout.LayoutParams(-1, -1));

            int type = Build.VERSION.SDK_INT >= 26
                    ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                    : WindowManager.LayoutParams.TYPE_PHONE;
            WindowManager.LayoutParams params = new WindowManager.LayoutParams(
                    width, height, type,
                    WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                            | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                    PixelFormat.TRANSLUCENT);
            params.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
            params.y = (int) (80 * density);
            params.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                    | WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE;
            windowManager.addView(frame, params);
            miniChatView = frame;
            miniChatWebView = web;
        } catch (Throwable t) {
            Log.e(TAG, "showMiniChat failed", t);
            hideMiniChat();
        }
    }

    private void hideMiniChat() {
        try {
            if (miniChatView != null && windowManager != null) {
                windowManager.removeView(miniChatView);
            }
        } catch (Throwable ignored) {
        }
        try {
            if (miniChatWebView != null) miniChatWebView.destroy();
        } catch (Throwable ignored) {
        }
        miniChatView = null;
        miniChatWebView = null;
    }

    @Override
    public void onDestroy() {
        hideMiniChat();
        try {
            if (overlayView != null && windowManager != null) {
                windowManager.removeView(overlayView);
            }
        } catch (Exception ignored) {
        }
        if (visibilityHandler != null) {
            visibilityHandler.removeCallbacks(visibilityCheck);
            visibilityHandler = null;
        }
        sRunning = false;
        overlayView = null;
        overlayMenu = null;
        menuExpanded = false;
        overlayParams = null;
        getSharedPreferences("sases_overlay", MODE_PRIVATE).edit()
                .putBoolean("running", false)
                .putLong("stopped_at", System.currentTimeMillis()).apply();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
