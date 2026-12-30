package com.sases.mobile;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.WindowManager;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;

/**
 * SASES 手机控制 P0（只读截图）。
 *
 * 约束：
 *  - 必须由用户通过系统 MediaProjection 授权弹窗手动同意（onActivityResult 回传 resultCode/data）。
 *  - 只做截图，不做任何输入注入。
 *  - 授权结果只保存在内存，进程退出即失效；用户可随时 stop() 撤销。
 */
public class SasesScreenCapture {

    public static final int REQUEST_CODE = 0x5A51;

    private static volatile SasesScreenCapture sInstance;

    private MediaProjection projection;
    private Context appContext;
    private VirtualDisplay virtualDisplay;
    private ImageReader imageReader;
    private int width;
    private int height;
    private int densityDpi;
    private boolean authorized;

    public static SasesScreenCapture getInstance() {
        if (sInstance == null) {
            synchronized (SasesScreenCapture.class) {
                if (sInstance == null) sInstance = new SasesScreenCapture();
            }
        }
        return sInstance;
    }

    public boolean isAuthorized() {
        return authorized && projection != null;
    }

    /** 构造系统授权 Intent（必须由 Activity 启动，用户手动同意）。 */
    public static Intent buildRequestIntent(Context ctx) {
        MediaProjectionManager mgr = (MediaProjectionManager) ctx.getSystemService(Context.MEDIA_PROJECTION_SERVICE);
        if (mgr == null) return null;
        return mgr.createScreenCaptureIntent();
    }

    /** 用户同意后回传 resultCode / data。 */
    public boolean onActivityResult(Context ctx, int resultCode, Intent data) {
        android.util.Log.e("SASES_SHOT", "SasesScreenCapture onActivityResult result=" + resultCode + " data=" + (data != null));
        if (resultCode != Activity.RESULT_OK || data == null) {
            authorized = false;
            return false;
        }
        try {
            MediaProjectionManager mgr = (MediaProjectionManager) ctx.getSystemService(Context.MEDIA_PROJECTION_SERVICE);
            if (mgr == null) return false;
            stop();
            appContext = ctx.getApplicationContext();
            Intent serviceIntent = new Intent(appContext, SasesScreenCaptureService.class);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                appContext.startForegroundService(serviceIntent);
            } else {
                appContext.startService(serviceIntent);
            }
            projection = mgr.getMediaProjection(resultCode, data);
            if (projection == null) {
                android.util.Log.e("SASES_SHOT", "getMediaProjection returned null");
                authorized = false;
                return false;
            }
            android.util.Log.e("SASES_SHOT", "getMediaProjection ok");
            WindowManager wm = (WindowManager) ctx.getSystemService(Context.WINDOW_SERVICE);
            DisplayMetrics dm = new DisplayMetrics();
            if (wm != null && wm.getDefaultDisplay() != null) {
                wm.getDefaultDisplay().getRealMetrics(dm);
            }
            width = Math.max(1, dm.widthPixels);
            height = Math.max(1, dm.heightPixels);
            densityDpi = dm.densityDpi > 0 ? dm.densityDpi : 320;

            imageReader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2);
            virtualDisplay = projection.createVirtualDisplay(
                    "sases-readonly-capture",
                    width, height, densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    imageReader.getSurface(), null, null);
            authorized = true;
            android.util.Log.e("SASES_SHOT", "authorized " + width + "x" + height);
            return true;
        } catch (Throwable t) {
            android.util.Log.e("SASES_SHOT", "MediaProjection setup failed", t);
            authorized = false;
            return false;
        }
    }

    /** 只读截图，返回 PNG base64；未授权返回 null。 */
    public String captureBase64() {
        if (!isAuthorized() || imageReader == null) return null;
        Image image = null;
        try {
            image = imageReader.acquireLatestImage();
            if (image == null) return null;
            Image.Plane[] planes = image.getPlanes();
            if (planes.length == 0) return null;
            ByteBuffer buffer = planes[0].getBuffer();
            int pixelStride = planes[0].getPixelStride();
            int rowStride = planes[0].getRowStride();
            int rowPadding = rowStride - pixelStride * width;
            Bitmap bmp = Bitmap.createBitmap(width + rowPadding / pixelStride, height, Bitmap.Config.ARGB_8888);
            bmp.copyPixelsFromBuffer(buffer);
            Bitmap cropped = Bitmap.createBitmap(bmp, 0, 0, width, height);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            cropped.compress(Bitmap.CompressFormat.PNG, 100, out);
            return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP);
        } catch (Throwable t) {
            return null;
        } finally {
            if (image != null) {
                try { image.close(); } catch (Throwable ignored) { }
            }
        }
    }

    /** 用户撤销 / 停止截图授权。 */
    public void stop() {
        authorized = false;
        try { if (virtualDisplay != null) virtualDisplay.release(); } catch (Throwable ignored) { }
        try { if (imageReader != null) imageReader.close(); } catch (Throwable ignored) { }
        try { if (projection != null) projection.stop(); } catch (Throwable ignored) { }
        try {
            if (appContext != null) {
                appContext.stopService(new Intent(appContext, SasesScreenCaptureService.class));
            }
        } catch (Throwable ignored) { }
        virtualDisplay = null;
        imageReader = null;
        projection = null;
    }
}
