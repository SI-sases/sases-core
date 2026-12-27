package com.sases.mobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

public class SasesBootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        SharedPreferences prefs = context.getSharedPreferences("sases_background", Context.MODE_PRIVATE);
        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent != null ? intent.getAction() : null)) {
            // Android normally disables an accessibility service after an app
            // update. Leave a flag so the background service can give the user
            // a one-tap route back to the system accessibility setting.
            prefs.edit().putBoolean("accessibility_recovery_needed", true).apply();
        }
        String token = prefs.getString("token", "");
        String baseUrl = prefs.getString("base_url", "");
        if (token.isEmpty() || baseUrl.isEmpty()) return;
        Intent service = new Intent(context, SasesBackgroundService.class);
        if (Build.VERSION.SDK_INT >= 26) {
            context.startForegroundService(service);
        } else {
            context.startService(service);
        }
    }
}
