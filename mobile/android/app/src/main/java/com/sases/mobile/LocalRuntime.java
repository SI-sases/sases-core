package com.sases.mobile;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.util.Log;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;

/**
 * Starts and shares the full local SASES runtime inside the official app
 * package. During migration the legacy local-prototype package must be stopped
 * before this runtime binds the standard local ports (HTTP 8765, Hive 8766).
 */
public final class LocalRuntime {
    public static final int LOCAL_PORT = 8765;
    private static final String TAG = "SASES_LOCAL_RUNTIME";
    private static final String BACKGROUND_PREFS = "sases_background";
    private static final Object LOCK = new Object();
    private static boolean sStarted = false;
    private static boolean sStarting = false;
    private static String sLastHzUrl = "";
    private static String sLastHzToken = "";

    private LocalRuntime() {
    }

    /**
     * Blocking startup helper. Call from a worker thread.
     */
    public static boolean ensureStarted(Context context) {
        Context app = context.getApplicationContext();
        synchronized (LOCK) {
            while (sStarting && !sStarted) {
                try {
                    LOCK.wait(2000L);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return false;
                }
            }
            if (sStarted) return true;
            sStarting = true;
        }
        try {
            if (!Python.isStarted()) {
                Python.start(new AndroidPlatform(app));
            }
            File wwwDir = new File(app.getFilesDir(), "www/static");
            copyAssetDir(app, "www/static", wwwDir);
            File dbFile = new File(app.getFilesDir(), "local_sases.db");
            String started = String.valueOf(Python.getInstance().getModule("local_server").callAttr(
                    "start", wwwDir.getAbsolutePath(), dbFile.getAbsolutePath(), LOCAL_PORT));
            synchronized (LOCK) {
                sStarted = true;
                sStarting = false;
                LOCK.notifyAll();
            }
            Log.i(TAG, "local server ready: " + started);
            return true;
        } catch (Throwable exc) {
            Log.e(TAG, "local server startup failed", exc);
            synchronized (LOCK) {
                sStarting = false;
                LOCK.notifyAll();
            }
            return false;
        }
    }

    /**
     * Bind the main app's HZ login token to the local runtime asynchronously.
     * Repeated calls with the same URL/token are cheap no-ops.
     */
    public static void applyHz(Context context, String baseUrl, String token) {
        if (baseUrl == null || token == null) return;
        final String url = baseUrl.trim().replaceAll("/+$", "");
        final String tok = token.trim();
        if (url.isEmpty() || tok.isEmpty()) return;
        synchronized (LOCK) {
            if (url.equals(sLastHzUrl) && tok.equals(sLastHzToken)) return;
        }
        final Context app = context.getApplicationContext();
        new Thread(() -> {
            if (!ensureStarted(app)) return;
            try {
                synchronized (LOCK) {
                    if (url.equals(sLastHzUrl) && tok.equals(sLastHzToken)) return;
                }
                Python.getInstance().getModule("local_core").callAttr(
                        "configure_remote_hz", url, tok, true);
                synchronized (LOCK) {
                    sLastHzUrl = url;
                    sLastHzToken = tok;
                }
                Log.i(TAG, "HZ connection bound to local runtime");
            } catch (Throwable exc) {
                Log.e(TAG, "HZ binding failed", exc);
            }
        }, "SASESLocalHzBind").start();
    }

    /**
     * Bind an HZ login obtained in the local primary mode, persist the token
     * for the native foreground service and apply the same HZ connection to
     * the local Python runtime. Mirrors MainActivity.startBackground().
     */
    public static void bindHzAndStartBackground(Context context, String baseUrl, String token) {
        if (baseUrl == null || token == null) return;
        final String url = baseUrl.trim().replaceAll("/+$", "");
        final String tok = token.trim();
        if (url.isEmpty() || tok.isEmpty()) return;
        final Context app = context.getApplicationContext();
        SharedPreferences prefs = app.getSharedPreferences(BACKGROUND_PREFS, Context.MODE_PRIVATE);
        prefs.edit().putString("token", tok).putString("base_url", url).apply();
        applyHz(app, url, tok);
        try {
            Intent service = new Intent(app, SasesBackgroundService.class);
            if (Build.VERSION.SDK_INT >= 26) {
                app.startForegroundService(service);
            } else {
                app.startService(service);
            }
            Log.i(TAG, "background service requested from local HZ login");
        } catch (Throwable exc) {
            Log.e(TAG, "background service start failed", exc);
        }
    }

    /**
     * Restore HZ binding from the existing background-service preferences.
     * Used when the local full mode starts before the remote HZ UI has been
     * opened in this app version. Caller must have started the local runtime.
     */
    public static void bindFromPrefsBlocking(Context context) {
        Context app = context.getApplicationContext();
        try {
            SharedPreferences prefs = app.getSharedPreferences(BACKGROUND_PREFS, Context.MODE_PRIVATE);
            String base = prefs.getString("base_url", "");
            String token = prefs.getString("token", "");
            if (base == null || token == null) return;
            final String url = base.trim().replaceAll("/+$", "");
            final String tok = token.trim();
            if (url.isEmpty() || tok.isEmpty()) return;
            synchronized (LOCK) {
                if (url.equals(sLastHzUrl) && tok.equals(sLastHzToken)) return;
            }
            Python.getInstance().getModule("local_core").callAttr(
                    "configure_remote_hz", url, tok, true);
            synchronized (LOCK) {
                sLastHzUrl = url;
                sLastHzToken = tok;
            }
            Log.i(TAG, "HZ connection restored from background preferences");
        } catch (Throwable exc) {
            Log.e(TAG, "HZ preference binding failed", exc);
        }
    }

    public static boolean hasHzLogin(Context context) {
        SharedPreferences prefs = context.getApplicationContext().getSharedPreferences(
                BACKGROUND_PREFS, Context.MODE_PRIVATE);
        String token = prefs.getString("token", "");
        String base = prefs.getString("base_url", "");
        return token != null && base != null && !token.trim().isEmpty() && !base.trim().isEmpty();
    }

    /**
     * Keep the existing native HZ notification/command foreground service alive
     * when the local primary mode is used directly. The service is meaningful
     * only when the main app has an HZ login in sases_background.
     */
    public static void startBackgroundServiceIfConfigured(Context context) {
        Context app = context.getApplicationContext();
        if (!hasHzLogin(app)) return;
        try {
            Intent service = new Intent(app, SasesBackgroundService.class);
            if (Build.VERSION.SDK_INT >= 26) {
                app.startForegroundService(service);
            } else {
                app.startService(service);
            }
            Log.i(TAG, "background service requested from local mode");
        } catch (Throwable exc) {
            Log.e(TAG, "background service start failed", exc);
        }
    }

    /**
     * Clear the local runtime's HZ binding on logout so a stale account token
     * is not left in the local database.
     */
    public static void clearHz(Context context) {
        final Context app = context.getApplicationContext();
        app.getSharedPreferences(BACKGROUND_PREFS, Context.MODE_PRIVATE).edit().remove("token").apply();
        new Thread(() -> {
            if (!ensureStarted(app)) return;
            try {
                Python.getInstance().getModule("local_core").callAttr("clear_remote_hz");
                synchronized (LOCK) {
                    sLastHzUrl = "";
                    sLastHzToken = "";
                }
                Log.i(TAG, "HZ connection cleared from local runtime");
            } catch (Throwable exc) {
                Log.e(TAG, "HZ binding clear failed", exc);
            }
        }, "SASESLocalHzClear").start();
    }

    private static void copyAssetDir(Context context, String assetPath, File target) throws Exception {
        String[] children = context.getAssets().list(assetPath);
        if (children == null || children.length == 0) return;
        if (!target.exists() && !target.mkdirs()) {
            throw new IllegalStateException("cannot create " + target);
        }
        for (String child : children) {
            String childAsset = assetPath + "/" + child;
            File childTarget = new File(target, child);
            String[] grandchildren = context.getAssets().list(childAsset);
            if (grandchildren != null && grandchildren.length > 0) {
                copyAssetDir(context, childAsset, childTarget);
            } else {
                copyAssetFile(context, childAsset, childTarget);
            }
        }
    }

    private static void copyAssetFile(Context context, String assetPath, File target) throws Exception {
        try (InputStream input = context.getAssets().open(assetPath);
             FileOutputStream output = new FileOutputStream(target)) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) > 0) {
                output.write(buffer, 0, read);
            }
        }
    }
}
