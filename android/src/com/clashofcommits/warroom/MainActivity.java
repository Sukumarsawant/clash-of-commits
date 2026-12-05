package com.clashofcommits.warroom;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Setup screen: backend address, your army, rules, opacity; then start the overlay and go back to the game. */
public class MainActivity extends Activity {
    private EditText url, tag, enemy, rules;
    static final String NO_VILLAGE = "(read from screen only)";
    private Spinner army, village;
    private final List<String> villages = new ArrayList<>();
    private TextView status, opacityLabel;
    private SeekBar opacity;
    private final List<String> armies = new ArrayList<>();
    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        SharedPreferences p = Api.prefs(this);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        col.setPadding(pad, pad, pad, pad);

        LinearLayout head = new LinearLayout(this);
        head.setGravity(android.view.Gravity.CENTER_VERTICAL);
        android.widget.ImageView logo = new android.widget.ImageView(this);
        logo.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
        logo.setPadding(dp(3), dp(3), dp(3), dp(3));
        android.graphics.drawable.GradientDrawable ring = new android.graphics.drawable.GradientDrawable();
        ring.setShape(android.graphics.drawable.GradientDrawable.OVAL);
        ring.setColor(Color.rgb(245, 185, 66));
        ring.setStroke(dp(2), Color.argb(90, 255, 255, 255));
        logo.setBackground(ring);
        logo.setOutlineProvider(android.view.ViewOutlineProvider.BACKGROUND);
        logo.setClipToOutline(true);
        try (java.io.InputStream in = getAssets().open("wizard1.png")) {
            logo.setImageBitmap(android.graphics.BitmapFactory.decodeStream(in));
        } catch (Exception ignored) {
        }
        head.addView(logo, new LinearLayout.LayoutParams(dp(48), dp(48)));
        TextView title = text("Vizzard", 22, Color.WHITE);
        title.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        title.setPadding(dp(12), 0, 0, 0);
        head.addView(title);
        col.addView(head);
        col.addView(text("Scouting, attack and defense overlay. The agents on your PC read the base and suggest "
                + "attacks, upgrades and layouts. It never taps or plays for you.", 13, MUTED));

        col.addView(label("Backend URL (War Room server on your PC; LDPlayer: 10.0.2.2)"));
        url = edit(p.getString("url", Api.DEFAULT_URL));
        col.addView(url);
        Button test = button("Test connection / load profiles", false);
        test.setOnClickListener(v -> testConnection());
        col.addView(test);

        army = new Spinner(this);
        army.setBackground(box());
        armies.add(p.getString("army", "profile: sample_attacker_th16.json"));
        army.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, armies));
        col.addView(label("…or your player tag (live from the CoC API, overrides the profile)"));
        tag = edit(p.getString("tag", ""));
        col.addView(tag);
        col.addView(label("Enemy player tag (optional: TH + heroes)"));
        enemy = edit(p.getString("enemy", ""));
        col.addView(enemy);
        village = new Spinner(this);
        village.setBackground(box());
        villages.add(p.getString("village", NO_VILLAGE));
        village.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, villages));
        col.addView(label("Rules, comma separated (e.g. no air attacks, avoid lalo)"));
        rules = edit(p.getString("rules", ""));
        col.addView(rules);

        opacityLabel = label("");
        col.addView(opacityLabel);
        opacity = new SeekBar(this);
        opacity.setMax(70);  // 30%..100%
        opacity.getProgressDrawable().setTint(Color.WHITE);
        opacity.getThumb().setTint(Color.WHITE);
        opacity.setProgress(p.getInt("alpha", 70) - 30);
        opacity.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar s, int v, boolean u) { showOpacity(); }
            public void onStartTrackingTouch(SeekBar s) {}
            public void onStopTrackingTouch(SeekBar s) {}
        });
        col.addView(opacity);
        showOpacity();

        Button perm = button("1. Allow 'display over other apps'", false);
        perm.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:" + getPackageName()))));
        col.addView(perm);
        Button dash = button("Open dashboard: agents, critiques, history", false);
        dash.setOnClickListener(v -> startActivity(new Intent(this, DashboardActivity.class)));
        col.addView(dash);
        Button start = button("2. Start overlay and go back to the game", true);
        start.setOnClickListener(v -> startOverlay());
        col.addView(start);
        Button stop = button("Stop overlay", false);
        stop.setOnClickListener(v -> stopService(new Intent(this, OverlayService.class)));
        col.addView(stop);

        status = text("", 13, STATUS);
        status.setTypeface(android.graphics.Typeface.create("sans-serif-medium", android.graphics.Typeface.NORMAL));
        col.addView(status);
        col.addView(text("\nHow to scout: war map → open the enemy base → zoom fully out → tap SCOUT on the overlay.",
                13, MUTED));

        ScrollView sv = new ScrollView(this);
        sv.setBackgroundColor(Color.BLACK);
        sv.addView(col);
        setContentView(sv);
        if (overlayShortcut(getIntent())) return;
        testConnection();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        overlayShortcut(intent);
    }

    /** Test shortcut: `am start -n <pkg>/.MainActivity --es action overlay|scout|attack` = start the overlay /
     *  press SCOUT / press START ATTACK on it, then go back to the game. Only presses the app's own buttons. */
    private boolean overlayShortcut(Intent intent) {
        String act = intent.getStringExtra("action");
        if (act == null || !Settings.canDrawOverlays(this)) return false;
        String a = "scout".equals(act) ? OverlayService.ACTION_SCOUT
                : "attack".equals(act) ? OverlayService.ACTION_ATTACK
                : "overlay".equals(act) ? OverlayService.ACTION_SHOW : null;
        if (a == null) return false;
        Intent i = new Intent(this, OverlayService.class);
        i.setAction(a);
        startForegroundService(i);
        moveTaskToBack(true);
        return true;
    }

    private void showOpacity() {
        opacityLabel.setText("Overlay opacity: " + (opacity.getProgress() + 30) + "%");
    }

    private void save() {
        Api.prefs(this).edit()
                .putString("url", url.getText().toString().trim())
                .putString("army", String.valueOf(army.getSelectedItem()))
                .putString("village", String.valueOf(village.getSelectedItem()))
                .putString("tag", tag.getText().toString().trim())
                .putString("enemy", enemy.getText().toString().trim())
                .putString("rules", rules.getText().toString().trim())
                .putInt("alpha", opacity.getProgress() + 30)
                .apply();
    }

    private void startOverlay() {
        save();
        if (!Settings.canDrawOverlays(this)) {
            status.setText("Overlay permission missing: tap button 1 and allow it, then come back.");
            status.setTextColor(Color.rgb(239, 68, 68));
            return;
        }
        Intent i = new Intent(this, OverlayService.class);
        i.setAction(OverlayService.ACTION_SHOW);
        startForegroundService(i);
        moveTaskToBack(true);  // back to Clash of Clans
    }

    private void testConnection() {
        save();
        status.setText("Connecting to " + Api.base(this) + " …");
        status.setTextColor(STATUS);
        new Thread(() -> {
            String base = findBackend();
            try {
                if (base == null) throw new Exception("no backend answered on " + candidates());
                String found = base;
                ui.post(() -> url.setText(found));
                Api.prefs(this).edit().putString("url", base).apply();
                JSONObject st = Api.get(base + "/status", 8000);
                JSONObject inp = Api.get(base + "/inputs", 8000);
                List<String> items = new ArrayList<>();
                JSONArray profiles = inp.getJSONArray("profiles");
                for (int i = 0; i < profiles.length(); i++) items.add("profile: " + profiles.getString(i));
                JSONArray arm = inp.getJSONArray("armies");
                for (int i = 0; i < arm.length(); i++) items.add("army: " + arm.getString(i));
                List<String> vItems = new ArrayList<>();
                vItems.add(NO_VILLAGE);
                JSONArray vil = inp.optJSONArray("villages");
                for (int i = 0; vil != null && i < vil.length(); i++) vItems.add(vil.getString(i));
                String msg = "Connected. Gemini " + (st.optBoolean("gemini") ? "on (" + st.optString("gemini_model") + ")" : "OFF")
                        + " · CoC API " + (st.optBoolean("coc_api") ? "on" : "off");
                ui.post(() -> {
                    String keep = String.valueOf(army.getSelectedItem());
                    armies.clear();
                    armies.addAll(items);
                    ((ArrayAdapter<?>) army.getAdapter()).notifyDataSetChanged();
                    int idx = items.indexOf(keep);
                    if (idx >= 0) army.setSelection(idx);
                    String keepV = String.valueOf(village.getSelectedItem());
                    villages.clear();
                    villages.addAll(vItems);
                    ((ArrayAdapter<?>) village.getAdapter()).notifyDataSetChanged();
                    int vi = vItems.indexOf(keepV);
                    if (vi >= 0) village.setSelection(vi);
                    status.setText(msg + (Settings.canDrawOverlays(this) ? "" : "\nOverlay permission not granted yet (button 1)."));
                    status.setTextColor(STATUS);
                });
            } catch (Exception e) {
                ui.post(() -> {
                    status.setText("Cannot reach the backend: " + e.getMessage()
                            + "\nType your PC's Wi-Fi IP above (ipconfig, e.g. http://192.168.1.20:8000) and allow"
                            + " port 8000 in Windows Firewall. Backend: uvicorn app.main:app --host 0.0.0.0 --port 8000");
                    status.setTextColor(Color.rgb(239, 68, 68));
                });
            }
        }).start();
    }

    /** URLs to try: what you typed, the classic emulator host alias, the emulator's gateway, adb-reverse. */
    private List<String> candidates() {
        List<String> c = new ArrayList<>();
        String typed = url.getText().toString().trim();
        if (!typed.isEmpty()) c.add(typed.endsWith("/") ? typed.substring(0, typed.length() - 1) : typed);
        c.add("http://10.0.2.2:8000");
        try {
            android.net.ConnectivityManager cm = getSystemService(android.net.ConnectivityManager.class);
            android.net.LinkProperties lp = cm.getLinkProperties(cm.getActiveNetwork());
            if (lp != null) {
                for (android.net.RouteInfo r : lp.getRoutes()) {
                    java.net.InetAddress g = r.getGateway();
                    if (g instanceof java.net.Inet4Address && !g.isAnyLocalAddress()) {
                        c.add("http://" + g.getHostAddress() + ":8000");
                    }
                }
            }
        } catch (Exception ignored) {}
        c.add("http://127.0.0.1:8000");
        for (String ip : HostIps.IPS) c.add("http://" + ip + ":8000");  // the build PC's addresses
        List<String> uniq = new ArrayList<>();
        for (String s : c) if (!uniq.contains(s)) uniq.add(s);
        return uniq;
    }

    private String findBackend() {
        for (String u : candidates()) {
            try {
                if (Api.get(u + "/health", 2500).optString("status").equals("ok")) return u;
            } catch (Exception ignored) {}
        }
        return null;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private TextView text(String s, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setPadding(0, dp(4), 0, dp(4));
        return t;
    }

    private static final int STATUS = Color.rgb(228, 228, 231);   // connection / status lines
    private static final int FIELD = Color.rgb(28, 28, 31);          // input boxes and secondary buttons: a hair off black
    private static final int MUTED = Color.rgb(161, 161, 170);   // same zinc as the overlay's secondary text

    private android.graphics.drawable.GradientDrawable box() {
        android.graphics.drawable.GradientDrawable d = new android.graphics.drawable.GradientDrawable();
        d.setColor(FIELD);
        d.setCornerRadius(dp(8));
        d.setStroke(Math.max(1, dp(1)), Color.argb(46, 255, 255, 255));
        return d;
    }

    private TextView label(String s) {
        TextView t = text(s, 12, MUTED);
        t.setPadding(0, dp(12), 0, dp(2));
        return t;
    }

    private EditText edit(String v) {
        EditText e = new EditText(this);
        e.setText(v);
        e.setSingleLine(true);
        e.setTextColor(Color.WHITE);
        e.setTextSize(14);
        e.setHintTextColor(Color.rgb(113, 113, 122));
        e.setBackground(box());
        e.setPadding(dp(12), dp(8), dp(12), dp(8));
        return e;
    }

    /** primary = white fill / black text (like SCOUT THIS BASE); otherwise translucent black with a thin border. */
    private Button button(String s, boolean primary) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        b.setTextColor(primary ? Color.BLACK : Color.WHITE);
        android.graphics.drawable.GradientDrawable d = box();
        if (primary) { d.setColor(Color.WHITE); d.setStroke(0, 0); }
        b.setBackground(d);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(44));
        lp.setMargins(0, dp(10), 0, 0);
        b.setLayoutParams(lp);
        return b;
    }
}
