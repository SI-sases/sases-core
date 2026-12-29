package com.sases.localprototype;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.widget.TextView;

import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;

public class MainActivity extends Activity {
    private static final String TAG = "SASES_LOCAL";
    private TextView status;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        status = new TextView(this);
        status.setTextSize(15);
        status.setPadding(36, 48, 36, 36);
        status.setText("Starting local Python runtime...");
        setContentView(status);
        Log.i(TAG, "ACTIVITY_CREATED");

        new Thread(() -> {
            try {
                Log.i(TAG, "PYTHON_START_BEGIN");
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(this));
                }
                Log.i(TAG, "PYTHON_START_DONE");
                File wwwDir = new File(getFilesDir(), "www/static");
                copyAssetDir("www/static", wwwDir);
                Log.i(TAG, "WWW_COPIED " + wwwDir.getAbsolutePath());
                Python py = Python.getInstance();
                File dbFile = new File(getFilesDir(), "local_sases.db");
                String started = String.valueOf(py.getModule("local_server").callAttr(
                        "start", wwwDir.getAbsolutePath(), dbFile.getAbsolutePath()));
                Log.i(TAG, "LOCAL_PYTHON_OK " + started);
                new Handler(Looper.getMainLooper()).post(() -> {
                    status.setText("Local Python ready; opening local node editor...");
                    Intent intent = new Intent();
                    intent.setClassName(MainActivity.this, "com.sases.localprototype.LocalWebActivity");
                    startActivity(intent);
                });
            } catch (Throwable exc) {
                Log.e(TAG, "LOCAL_PYTHON_FAILED", exc);
                new Handler(Looper.getMainLooper()).post(() -> status.setText("LOCAL_PYTHON_FAILED\n" + exc));
            }
        }).start();
    }

    private void copyAssetDir(String assetPath, File target) throws Exception {
        String[] children = getAssets().list(assetPath);
        if (children == null || children.length == 0) return;
        if (!target.exists() && !target.mkdirs()) {
            throw new IllegalStateException("cannot create " + target);
        }
        for (String child : children) {
            String childAsset = assetPath + "/" + child;
            File childTarget = new File(target, child);
            String[] grandchildren = getAssets().list(childAsset);
            if (grandchildren != null && grandchildren.length > 0) {
                copyAssetDir(childAsset, childTarget);
            } else {
                copyAssetFile(childAsset, childTarget);
            }
        }
    }

    private void copyAssetFile(String assetPath, File target) throws Exception {
        try (InputStream input = getAssets().open(assetPath);
             FileOutputStream output = new FileOutputStream(target)) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) > 0) {
                output.write(buffer, 0, read);
            }
        }
    }
}
