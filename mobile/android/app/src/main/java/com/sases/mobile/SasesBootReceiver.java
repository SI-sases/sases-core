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
            // SASES no longer auto-prompts for accessibility recovery after an
            // update. Users who need remote control can open it from settings
            // (the Android system confirmation still applies).
            prefs.edit().putBoolean("accessibility_recovery_needed", false).apply();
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
