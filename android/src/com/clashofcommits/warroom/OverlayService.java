package com.clashofcommits.warroom;

import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Iterator;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Runs in the background (foreground service) and draws a semi-transparent panel over Clash of Clans.
 * SCOUT: hide the panel -> PC backend screenshots the emulator -> panel comes back -> agents plan
 * (live progress) -> attack plans with 1/2/3-star chances. Nothing is ever sent to the game.
 */
public class OverlayService extends Service {
    static final String ACTION_SHOW = "show";
    static final String ACTION_SCOUT = "scout";
    private static final String CHANNEL = "warroom";

    private WindowManager wm;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private LinearLayout panel;
    private TextView bubble, status, log;
    private ScrollView logScroll;
    private Button scoutBtn, attackBtn, defenseBtn, nextBtn, backBtn;
    private LinearLayout defenseMenu, guideRow;
    private android.widget.EditText tagField, enemyField;
    private final AtomicBoolean cancelled = new AtomicBoolean(false);
    // attack mode
    private int lastRunId = -1;
    private JSONArray attackSteps;
    private long attackStart = -1;          // uptime ms of the first drop; -1 = waiting for the first touch
    private boolean attacking = false;
    private int spoken = -1;
    private MarkerView markers;
    private WindowManager.LayoutParams markerLp;
    private final Runnable ticker = this::tick;
    private WindowManager.LayoutParams panelLp, bubbleLp;
    private boolean expanded = true, busy = false;
    private TextToSpeech tts;

    @Override
    public IBinder onBind(Intent i) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "War Room overlay", NotificationManager.IMPORTANCE_LOW));
        tts = new TextToSpeech(this, s -> { if (s == TextToSpeech.SUCCESS) tts.setLanguage(Locale.US); });
        buildViews();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, CHANNEL)
                .setContentTitle("CoC War Room overlay is running")
                .setContentText("Tap to change settings")
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentIntent(open)
                .build();
        startForeground(1, n);
        applyAlpha();
        // test hook: `adb shell am start-foreground-service -a scout -n <pkg>/.OverlayService` = pressing SCOUT
        if (intent != null && ACTION_SCOUT.equals(intent.getAction())) ui.postDelayed(this::scout, 800);
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        ui.removeCallbacks(ticker);
        if (markers != null) try { wm.removeView(markers); } catch (Exception ignored) {}
        try { wm.removeView(panel); } catch (Exception ignored) {}
        try { wm.removeView(bubble); } catch (Exception ignored) {}
        if (tts != null) tts.shutdown();
        super.onDestroy();
    }

    // ---------- views ----------

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private WindowManager.LayoutParams params(int w, int h, int x, int y) {
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(w, h,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                // not focusable: the game keeps the keyboard/touch focus; touches outside the panel go to the game
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        lp.x = x;
        lp.y = y;
        return lp;
    }

    private GradientDrawable bg(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radius));
        return d;
    }

    private Button small(String s) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTextColor(Color.WHITE);
        b.setBackground(bg(Color.argb(200, 55, 65, 81), 6));
        b.setMinWidth(0);
        b.setMinHeight(0);
        b.setMinimumWidth(dp(34));
        b.setMinimumHeight(dp(30));
        b.setPadding(dp(8), dp(2), dp(8), dp(2));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(30));
        lp.setMargins(dp(3), 0, 0, 0);
        b.setLayoutParams(lp);
        return b;
    }

    @SuppressLint("ClickableViewAccessibility")
    private void buildViews() {
        // collapsed bubble
        bubble = new TextView(this);
        bubble.setText("⚔");
        bubble.setTextSize(22);
        bubble.setGravity(Gravity.CENTER);
        bubble.setTextColor(Color.BLACK);
        bubble.setBackground(bg(Color.rgb(245, 158, 11), 28));
        bubbleLp = params(dp(52), dp(52), dp(8), dp(120));

        // expanded panel
        panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(10), dp(8), dp(10), dp(10));
        panel.setBackground(bg(Color.argb(215, 17, 24, 39), 12));

        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText("⚔ War Room");
        title.setTextColor(Color.rgb(245, 158, 11));
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextSize(15);
        header.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        Button fade = small("◐");
        fade.setOnClickListener(v -> cycleAlpha());
        Button min = small("—");
        min.setOnClickListener(v -> setExpanded(false));
        Button close = small("✕");
        close.setOnClickListener(v -> stopSelf());
        Button eye = small("👁");
        eye.setOnClickListener(v -> toggleBuildingOverlay());
        header.addView(eye);
        header.addView(fade);
        header.addView(min);
        header.addView(close);
        panel.addView(header);

        status = new TextView(this);
        status.setTextColor(Color.rgb(156, 163, 175));
        status.setTextSize(11);
        status.setText("Open the enemy base, zoom fully out, then SCOUT.");
        panel.addView(status);

        tagField = field("Your player tag, e.g. #8U0C2C82L", Api.prefs(this).getString("tag", ""));
        enemyField = field("Enemy tag (optional)", Api.prefs(this).getString("enemy", ""));
        panel.addView(tagField);
        panel.addView(enemyField);

        scoutBtn = new Button(this);
        scoutBtn.setText("🔍  SCOUT THIS BASE");
        scoutBtn.setAllCaps(false);
        scoutBtn.setTypeface(Typeface.DEFAULT_BOLD);
        scoutBtn.setTextColor(Color.BLACK);
        scoutBtn.setBackground(bg(Color.rgb(245, 158, 11), 8));
        scoutBtn.setOnClickListener(v -> { if (busy && !attacking) cancelScout(); else scout(); });
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(42));
        blp.setMargins(0, dp(6), 0, dp(6));
        panel.addView(scoutBtn, blp);

        attackBtn = new Button(this);
        attackBtn.setText("⚔  START ATTACK");
        attackBtn.setAllCaps(false);
        attackBtn.setTypeface(Typeface.DEFAULT_BOLD);
        attackBtn.setTextColor(Color.WHITE);
        attackBtn.setBackground(bg(Color.rgb(185, 28, 28), 8));
        attackBtn.setOnClickListener(v -> { if (attacking) stopAttack("Attack stopped."); else startAttack(); });
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(40));
        alp.setMargins(0, 0, 0, dp(6));
        panel.addView(attackBtn, alp);

        defenseBtn = new Button(this);
        defenseBtn.setText("🛡  DEFENSE ▾");
        defenseBtn.setAllCaps(false);
        defenseBtn.setTypeface(Typeface.DEFAULT_BOLD);
        defenseBtn.setTextColor(Color.WHITE);
        defenseBtn.setBackground(bg(Color.rgb(29, 78, 216), 8));
        defenseBtn.setOnClickListener(v -> toggleDefenseMenu());
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(40));
        dlp.setMargins(0, 0, 0, dp(4));
        panel.addView(defenseBtn, dlp);

        defenseMenu = new LinearLayout(this);
        defenseMenu.setOrientation(LinearLayout.VERTICAL);
        LinearLayout r1 = new LinearLayout(this);
        r1.addView(menuButton("💡 UPGRADE SUGGESTIONS", Color.rgb(22, 163, 74), v -> startDefense()));
        r1.addView(menuButton("🧩 LAYOUT OVERLAY", Color.rgb(124, 58, 237), v -> layoutOverlay()));
        defenseMenu.addView(r1);
        defenseMenu.setVisibility(View.GONE);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        mlp.setMargins(0, 0, 0, dp(6));
        panel.addView(defenseMenu, mlp);

        guideRow = new LinearLayout(this);
        backBtn = menuButton("◀ BACK", Color.rgb(55, 65, 81), v -> guideBack());
        nextBtn = menuButton("NEXT ▶", Color.rgb(245, 158, 11), v -> guideNext());
        nextBtn.setTextColor(Color.BLACK);
        guideRow.addView(backBtn);
        guideRow.addView(nextBtn);
        guideRow.addView(menuButton("✖ END", Color.rgb(185, 28, 28), v -> endGuide("Guide ended.")));
        guideRow.setVisibility(View.GONE);
        panel.addView(guideRow, mlp);

        status.setOnClickListener(v -> { if (attacking && attackStart < 0) startTimer("started by hand"); });
        // first touch anywhere on the game = first troop/spell/hero deployed -> start the attack timer
        panel.setOnTouchListener((v, e) -> {
            if (e.getAction() == MotionEvent.ACTION_OUTSIDE && attacking && attackStart < 0) {
                startTimer("first drop detected");
            }
            return false;
        });

        log = new TextView(this);
        log.setTextColor(Color.WHITE);
        log.setTextSize(11);
        log.setTypeface(Typeface.MONOSPACE);
        logScroll = new ScrollView(this);
        logScroll.addView(log);
        panel.addView(logScroll, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(230)));

        int screenW = getResources().getDisplayMetrics().widthPixels;
        panelLp = params(dp(330), WindowManager.LayoutParams.WRAP_CONTENT, screenW - dp(345), dp(10));
        panelLp.flags |= WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH;

        View.OnTouchListener drag = new View.OnTouchListener() {
            int sx, sy;
            float tx, ty;
            boolean moved;

            @Override
            public boolean onTouch(View v, MotionEvent e) {
                WindowManager.LayoutParams lp = v == bubble ? bubbleLp : panelLp;
                View win = v == bubble ? bubble : panel;
                switch (e.getAction()) {
                    case MotionEvent.ACTION_DOWN:
                        sx = lp.x; sy = lp.y; tx = e.getRawX(); ty = e.getRawY(); moved = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        int dx = (int) (e.getRawX() - tx), dy = (int) (e.getRawY() - ty);
                        if (Math.abs(dx) + Math.abs(dy) > dp(6)) moved = true;
                        lp.x = sx + dx; lp.y = sy + dy;
                        wm.updateViewLayout(win, lp);
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (!moved && v == bubble) setExpanded(true);
                        return true;
                }
                return false;
            }
        };
        bubble.setOnTouchListener(drag);
        title.setOnTouchListener((v, e) -> drag.onTouch(panel, e) || true);

        wm.addView(panel, panelLp);
    }

    /** 👁: show/hide only the building overlay. The panel's — button minimizes only the panel, so you can
     *  see the buildings without the box, or the screen without the buildings. */
    private void toggleBuildingOverlay() {
        if (markers == null) { status.setText("No building overlay yet: run Layout Overlay or Upgrade Suggestions."); return; }
        boolean show = markers.getVisibility() != View.VISIBLE;
        markers.setVisibility(show ? View.VISIBLE : View.INVISIBLE);
        status.setText(show ? "Building overlay shown." : "Building overlay hidden (press 👁 to show it again).");
    }

    private void setExpanded(boolean ex) {
        if (ex == expanded) return;
        expanded = ex;
        if (ex) { wm.removeView(bubble); wm.addView(panel, panelLp); }
        else { wm.removeView(panel); wm.addView(bubble, bubbleLp); }
        applyAlpha();
    }

    private void applyAlpha() {
        float a = Api.prefs(this).getInt("alpha", 70) / 100f;
        panelLp.alpha = a;
        bubbleLp.alpha = Math.max(a, 0.6f);
        try { wm.updateViewLayout(expanded ? panel : bubble, expanded ? panelLp : bubbleLp); } catch (Exception ignored) {}
    }

    private void cycleAlpha() {
        int a = Api.prefs(this).getInt("alpha", 70);
        int next = a >= 90 ? 40 : a >= 70 ? 90 : a >= 55 ? 70 : 55;
        Api.prefs(this).edit().putInt("alpha", next).apply();
        applyAlpha();
        status.setText("Opacity " + next + "%");
    }

    // text fields inside the overlay: the window is normally not focusable (so the game keeps its touches);
    // it becomes focusable only while you type
    @SuppressLint("ClickableViewAccessibility")
    private android.widget.EditText field(String hint, String value) {
        android.widget.EditText e = new android.widget.EditText(this);
        e.setHint(hint);
        e.setText(value);
        e.setSingleLine(true);
        e.setTextSize(12);
        e.setTextColor(Color.WHITE);
        e.setHintTextColor(Color.rgb(107, 114, 128));
        e.setBackground(bg(Color.argb(200, 31, 41, 55), 6));
        e.setPadding(dp(8), dp(4), dp(8), dp(4));
        e.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(34));
        lp.setMargins(0, dp(2), 0, 0);
        e.setLayoutParams(lp);
        e.setOnTouchListener((v, ev) -> {
            if (ev.getAction() == MotionEvent.ACTION_DOWN) typing(true, e);
            return false;
        });
        e.setOnEditorActionListener((v, action, ev) -> { saveFields(); typing(false, e); return true; });
        return e;
    }

    private void typing(boolean on, View target) {
        if (on) panelLp.flags &= ~WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        else panelLp.flags |= WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        try { wm.updateViewLayout(panel, panelLp); } catch (Exception ignored) {}
        android.view.inputmethod.InputMethodManager imm =
                (android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        if (on) {
            target.post(() -> { target.requestFocus(); imm.showSoftInput(target, 0); });
        } else {
            imm.hideSoftInputFromWindow(target.getWindowToken(), 0);
            target.clearFocus();
        }
    }

    /** Always use what is in the fields right now (changed or not): saved before every scout/attack. */
    private void saveFields() {
        Api.prefs(this).edit()
                .putString("tag", tagField.getText().toString().trim())
                .putString("enemy", enemyField.getText().toString().trim()).apply();
    }

    private void line(String s) {
        log.append(s + "\n");
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_DOWN));
    }

    // ---------- scouting ----------

    private void scout() {
        if (busy) return;
        saveFields();
        typing(false, tagField);
        busy = true;
        cancelled.set(false);
        scoutBtn.setText("✖  CANCEL SCOUTING");
        attackBtn.setEnabled(false);
        log.setText("");
        status.setText("Hiding overlay and taking a screenshot…");
        // the PC grabs the emulator screen: get out of the picture first
        panelLp.alpha = 0f;
        wm.updateViewLayout(panel, panelLp);
        String base = Api.base(this);
        ui.postDelayed(() -> new Thread(() -> runScout(base)).start(), 450);
    }

    private void cancelScout() {
        cancelled.set(true);
        String base = Api.base(this);
        new Thread(() -> { try { Api.post(base + "/cancel", null, 5000); } catch (Exception ignored) {} }).start();
        Api.abort();
        busy = false;
        attackBtn.setEnabled(true);
        scoutBtn.setText("🔍  SCOUT THIS BASE");
        applyAlpha();
        status.setTextColor(Color.rgb(156, 163, 175));
        status.setText("Scouting cancelled.");
        log.setText("");
    }

    private void runScout(String base) {
        AtomicBoolean done = new AtomicBoolean(false);
        try {
            JSONObject cap;
            try {
                cap = Api.post(base + "/capture", null, 30000);
            } finally {
                ui.post(this::applyAlpha);
            }
            String img = cap.getString("name");
            ui.post(() -> status.setText("Reading the base…"));
            new Thread(() -> followEvents(base, done)).start();
            JSONObject body = Api.scoutBody(this);
            body.put("image_file", img);
            JSONObject r = Api.post(base + "/scout", body, 300000);
            done.set(true);
            if (!cancelled.get()) ui.post(() -> showResult(r));
        } catch (Exception e) {
            done.set(true);
            if (cancelled.get()) return;  // the user pressed CANCEL: already handled
            ui.post(() -> {
                busy = false;
                attackBtn.setEnabled(true);
                scoutBtn.setText("🔍  SCOUT THIS BASE");
                status.setText("Scouting failed");
                status.setTextColor(Color.rgb(239, 68, 68));
                line("ERROR: " + e.getMessage());
            });
        }
    }

    /** Poll the agents' live events so the panel never looks stuck. */
    private void followEvents(String base, AtomicBoolean done) {
        int after = 0;
        while (!done.get()) {
            try {
                Thread.sleep(1000);
                JSONObject r = Api.get(base + "/events?after=" + after, 5000);
                after = r.getInt("next");
                JSONArray evs = r.getJSONArray("events");
                for (int i = 0; i < evs.length(); i++) {
                    JSONObject e = evs.getJSONObject(i);
                    String txt = e.getString("agent") + ": " + e.getString("content");
                    String shortTxt = txt.length() > 110 ? txt.substring(0, 110) + "…" : txt;
                    if (!done.get() && !cancelled.get()) ui.post(() -> status.setText(shortTxt));
                }
            } catch (Exception ignored) {
                // keep polling; the main request reports real errors
            }
        }
    }

    private void showResult(JSONObject r) {
        busy = false;
        attackBtn.setEnabled(true);
        scoutBtn.setText("🔍  SCOUT AGAIN");
        lastRunId = r.optInt("run_id", -1);
        status.setTextColor(Color.rgb(34, 197, 94));
        status.setText("✔ Scouting completed. Train this army, then START ATTACK.");
        log.setText("");
        try {
            JSONObject an = r.getJSONObject("analysis");
            JSONObject en = an.optJSONObject("enemy");
            String who = en != null && !en.optString("name").isEmpty()
                    ? en.optString("name") + " · TH" + en.optInt("town_hall") + heroLine(en)
                    : "TH" + an.getInt("town_hall") + " base";
            line("ENEMY  " + who);
            JSONObject fr = r.optJSONObject("framing");
            JSONArray fw = fr == null ? null : fr.optJSONArray("warnings");
            if (fw != null && fw.length() > 0) line("⚠ " + fw.getString(0));
            JSONArray sc = r.getJSONArray("scenarios");
            if (sc.length() == 0) { line(""); line("No plan fits your army and rules."); return; }
            JSONObject best = sc.getJSONObject(0);
            line("");
            line("BEST: " + best.getString("name"));
            line("1★ " + Api.pct(best.getDouble("p1")) + "   2★ " + Api.pct(best.getDouble("p2"))
                    + "   3★ " + Api.pct(best.getDouble("p3")));
            line("TRAIN: " + counts(best.getJSONObject("army"), false));
            line("SPELLS: " + counts(best.getJSONObject("spells"), true)
                    + (best.isNull("siege") ? "" : " · " + best.getString("siege")));
            if (!best.optString("notes").isEmpty()) line("WHY: " + best.optString("notes"));
            line("");
            JSONArray dep = best.optJSONArray("deploy");
            for (int k = 0; dep != null && k < Math.min(6, dep.length()); k++) {
                JSONObject d = dep.getJSONObject(k);
                line(String.format(Locale.US, "%ds  %s%s %s", d.optInt("t"), d.optInt("count", 1) > 1 ? d.optInt("count") + "× " : "",
                        d.optString("unit").replace(" Spell", ""), d.optString("note")));
            }
            if (dep != null && dep.length() > 6) line("… +" + (dep.length() - 6) + " more steps (START ATTACK shows them on screen)");
            for (int i = 1; i < sc.length(); i++) {
                JSONObject o = sc.getJSONObject(i);
                line("");
                line("ALT " + i + ": " + o.getString("name") + "  1★ " + Api.pct(o.getDouble("p1"))
                        + " 2★ " + Api.pct(o.getDouble("p2")) + " 3★ " + Api.pct(o.getDouble("p3")));
            }
        } catch (Exception e) {
            line("Could not show the result: " + e.getMessage());
        }
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_UP));  // show the best plan first, not the last line
        tts.speak(r.optString("summary", "Scouting completed"), TextToSpeech.QUEUE_FLUSH, null, "scout");
    }

    private static String heroLine(JSONObject en) {
        StringBuilder h = new StringBuilder();
        JSONArray hs = en.optJSONArray("heroes");
        for (int i = 0; hs != null && i < hs.length(); i++) {
            JSONObject x = hs.optJSONObject(i);
            String[] w = x.optString("name").split(" ");
            h.append(h.length() > 0 ? ", " : " · ").append(w[w.length - 1]).append(" ").append(x.optInt("level"));
        }
        return h.toString();
    }

    // ---------- defense mode (own village) ----------
    // Menu: START DEFENSE (guided upgrade: tap Builders -> we read the list -> circle the best row or say wait),
    // SUGGESTIONS (storages, builders, war timing, queue, placement outlines), MOVE BUILDINGS (arrows from where
    // a building is to where it should be), LAYOUT EDITOR (empty layout: circle the tray item, outline its spot).
    // The player does every tap and drag; we only draw.

    private String guideMode = "";        // "", "upgrade", "move", "editor"
    private int guideStep = 0;
    private JSONArray guideSteps = new JSONArray();
    private JSONObject builderButton;     // where the Builders button is on screen (from vision), else default

    private Button menuButton(String text, int color, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextColor(Color.WHITE);
        b.setBackground(bg(color, 8));
        b.setOnClickListener(l);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(36), 1);
        lp.setMargins(dp(2), 0, dp(2), 0);
        b.setLayoutParams(lp);
        return b;
    }

    private void toggleDefenseMenu() {
        boolean show = defenseMenu.getVisibility() != View.VISIBLE;
        defenseMenu.setVisibility(show ? View.VISIBLE : View.GONE);
        defenseBtn.setText(show ? "🛡  DEFENSE ▴" : "🛡  DEFENSE ▾");
        if (show) {
            status.setTextColor(Color.rgb(156, 163, 175));
            status.setText("UPGRADE SUGGESTIONS: tells you the best upgrade right now.\n"
                    + "LAYOUT OVERLAY: ghost of the ideal base to build under (open a layout, zoom out).");
        }
    }

    private void endGuide(String msg) {
        guideMode = "";
        guideSteps = new JSONArray();
        guideRow.setVisibility(View.GONE);
        if (markers != null) {
            try { wm.removeView(markers); } catch (Exception ignored) {}
            markers = null;
        }
        if (msg != null) status.setText(msg);
    }

    /** Hide the panel, capture the screen, start a backend job and poll it (no long HTTP request to time out). */
    private void runJob(String path, String busyText, JobDone onDone) {
        if (busy || attacking) return;
        busy = true;
        saveFields();
        status.setTextColor(Color.rgb(156, 163, 175));
        status.setText("Hiding overlay and capturing your screen…");
        if (markers != null) markers.setVisibility(View.INVISIBLE);
        panelLp.alpha = 0f;
        wm.updateViewLayout(panel, panelLp);
        String base = Api.base(this);
        ui.postDelayed(() -> new Thread(() -> {
            try {
                JSONObject cap;
                try {
                    cap = Api.post(base + "/capture", null, 30000);
                } finally {
                    ui.post(() -> { applyAlpha(); if (markers != null) markers.setVisibility(View.VISIBLE); });
                }
                String img = cap.getString("name");
                ui.post(() -> status.setText(busyText + "\n(screenshot " + img + ")"));
                JSONObject body = Api.villageBody(this).put("image_file", img).put("background", true);
                String job = Api.post(base + path, body, 30000).getString("job");
                long until = System.currentTimeMillis() + 300000;
                while (System.currentTimeMillis() < until) {
                    Thread.sleep(1000);
                    JSONObject j;
                    try {
                        j = Api.get(base + "/jobs/" + job, 10000);
                    } catch (Exception netHiccup) {
                        continue;  // one lost poll is fine: the job keeps running on the PC
                    }
                    String state = j.optString("state");
                    String prog = j.optString("progress");
                    if ("done".equals(state)) {
                        JSONObject r = j.getJSONObject("result");
                        ui.post(() -> {
                            busy = false;
                            try {
                                onDone.done(r);
                            } catch (Exception e) {
                                line("Could not show the result: " + e.getMessage());
                            }
                        });
                        return;
                    }
                    if ("error".equals(state)) throw new Exception(j.optString("error"));
                    ui.post(() -> status.setText("⏳ " + prog));
                }
                throw new Exception("the PC took more than 5 minutes; check the backend window");
            } catch (Exception e) {
                ui.post(() -> {
                    busy = false;
                    status.setText("Defense failed");
                    status.setTextColor(Color.rgb(239, 68, 68));
                    line("ERROR: " + e.getMessage());
                });
            }
        }).start(), 450);
    }

    interface JobDone { void done(JSONObject r) throws Exception; }

    private void showLines(JSONObject r) {
        log.setText("");
        JSONArray lines = r.optJSONArray("lines");
        for (int i = 0; lines != null && i < lines.length(); i++) line(lines.optString(i));
        JSONArray notes = r.optJSONArray("notes");
        for (int i = 0; notes != null && i < notes.length(); i++) line("⚠ " + notes.optString(i));
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_UP));
    }

    // START DEFENSE: step 1 circle the Builders button; NEXT reads the opened list and circles the best upgrade
    private void startDefense() {
        endGuide(null);
        guideMode = "upgrade";
        guideStep = 0;
        JSONObject at = builderButton != null ? builderButton : defaultBuilderButton();
        showGuide(new JSONArray().put(mark(at.optDouble("u"), at.optDouble("v"), "1. Tap Build", "tap")));
        guideRow.setVisibility(View.VISIBLE);
        backBtn.setVisibility(View.GONE);
        nextBtn.setVisibility(View.VISIBLE);
        nextBtn.setText("NEXT ▶ (list is open)");
        log.setText("");
        line("1. Tap the Build button (circled, bottom right) to open the list of possible upgrades.");
        line("2. When the list is open, press NEXT. The agents check your base (air / ground / troops),");
        line("   your storages and the war start time, then circle the best upgrade or say wait.");
        status.setTextColor(Color.rgb(245, 158, 11));
        status.setText("Tap the circled Build button, then NEXT.");
        tts.speak("Tap the build button, then press next.", TextToSpeech.QUEUE_FLUSH, null, "g1");
    }

    private JSONObject defaultBuilderButton() {
        try { return new JSONObject().put("u", 0.93).put("v", 0.88); } catch (Exception e) { return new JSONObject(); }
    }

    private void readUpgradeList() {
        runJob("/village/upgrade-pick", "Reading the upgrade list and checking your base…", r -> {
            showLines(r);
            JSONObject mk = r.optJSONObject("marker");
            String verdict = r.optString("verdict");
            if (mk != null) {
                showGuide(new JSONArray().put(mark(mk.optDouble("u"), mk.optDouble("v"), mk.optString("label"), "to")));
                status.setTextColor(Color.rgb(34, 197, 94));
                status.setText("✔ Tap the circled upgrade, then Upgrade at the bottom and confirm. NEXT = check again.");
            } else {
                showGuide(new JSONArray());
                status.setTextColor(Color.rgb(245, 158, 11));
                status.setText("✋ " + r.optString("advice"));
            }
            nextBtn.setText("NEXT ▶ (read again)");
            tts.speak(("upgrade".equals(verdict) ? "Upgrade " + r.optJSONObject("best").optString("name")
                    : r.optString("advice")), TextToSpeech.QUEUE_FLUSH, null, "g2");
        });
    }

    // LAYOUT OVERLAY: open an existing layout or a new empty one, zoom out. A full ghost base (low opacity,
    // every building named, walls grey) is drawn on the grid: drag your real buildings under their ghosts.
    private void layoutOverlay() {
        endGuide(null);
        runJob("/village/layout-guide", "Aligning the ghost base to your grid…", r -> {
            showLines(r);
            JSONArray m = r.optJSONArray("markers");
            if (m == null || m.length() == 0) { status.setText("Could not plan the layout."); return; }
            guideMode = "layout";
            ensureMarkers();
            markers.setPlacement(m);
            markers.setGhost(true);
            guideRow.setVisibility(View.VISIBLE);
            backBtn.setVisibility(View.GONE);
            nextBtn.setVisibility(View.VISIBLE);
            nextBtn.setText("↻ REALIGN");
            status.setTextColor(Color.rgb(34, 197, 94));
            status.setText("✔ Ghost base shown. Drag each real building (from the tray or the village) onto its ghost: "
                    + "red defense, purple army, yellow resource, cyan walls. Not lined up? Zoom out fully and press REALIGN.");
            tts.speak("Ghost base ready. Drag your buildings under it.", TextToSpeech.QUEUE_FLUSH, null, "lay");
        });
    }

    private void guideNext() {
        if ("upgrade".equals(guideMode)) readUpgradeList();
        else if ("layout".equals(guideMode)) layoutOverlay();
    }

    private void guideBack() { }

    private JSONObject mark(double u, double v, String label, String color) {
        try {
            return new JSONObject().put("u", u).put("v", v).put("label", label).put("color", color);
        } catch (Exception e) {
            return new JSONObject();
        }
    }

    private void showGuide(JSONArray marks) {
        ensureMarkers();
        markers.setGuide(marks);
    }

    /** Full-screen touch-through layer under the panel (shared by attack and defense modes). */
    private void ensureMarkers() {
        if (markers != null) return;
        markers = new MarkerView(this);
        markerLp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        markerLp.gravity = Gravity.TOP | Gravity.START;
        markerLp.alpha = Math.max(0.7f, Api.prefs(this).getInt("alpha", 70) / 100f);
        wm.addView(markers, markerLp);
        // keep the panel above the markers
        wm.removeView(expanded ? panel : bubble);
        wm.addView(expanded ? panel : bubble, expanded ? panelLp : bubbleLp);
    }

    // ---------- attack mode ----------

    private void startAttack() {
        if (busy) return;
        busy = true;
        attackBtn.setEnabled(false);
        attackBtn.setText("⏳  READING YOUR ARMY…");
        log.setText("");
        status.setText("Hiding overlay and reading your troop bar…");
        panelLp.alpha = 0f;
        wm.updateViewLayout(panel, panelLp);
        String base = Api.base(this);
        ui.postDelayed(() -> new Thread(() -> {
            try {
                JSONObject cap;
                try {
                    cap = Api.post(base + "/capture", null, 30000);
                } finally {
                    ui.post(this::applyAlpha);
                }
                JSONObject body = new JSONObject().put("image_file", cap.getString("name"));
                if (lastRunId > 0) body.put("run_id", lastRunId);
                JSONObject r = Api.post(base + "/attack/start", body, 90000);
                ui.post(() -> onAttackPlan(r));
            } catch (Exception e) {
                ui.post(() -> {
                    busy = false;
                    attackBtn.setEnabled(true);
                    attackBtn.setText("⚔  START ATTACK");
                    status.setText("Attack plan failed");
                    status.setTextColor(Color.rgb(239, 68, 68));
                    line("ERROR: " + e.getMessage());
                });
            }
        }).start(), 450);
    }

    private void onAttackPlan(JSONObject r) {
        busy = false;
        attacking = true;
        attackStart = -1;
        spoken = -1;
        attackSteps = r.optJSONArray("steps");
        if (attackSteps == null) attackSteps = new JSONArray();
        attackBtn.setEnabled(true);
        attackBtn.setText("■  STOP ATTACK");
        status.setTextColor(Color.rgb(245, 158, 11));
        status.setText("Deploy your first unit: the timer starts at your first touch.");
        log.setText("");
        line((r.optString("mode").equals("suggested") ? "Scouted plan: " : "Custom army → ") + r.optString("scenario")
                + " · enter " + r.optString("entry_side")
                + (r.optDouble("p1", 0) > 0 ? "  1★ " + Api.pct(r.optDouble("p1")) + " 2★ " + Api.pct(r.optDouble("p2"))
                + " 3★ " + Api.pct(r.optDouble("p3")) : ""));
        JSONArray notes = r.optJSONArray("notes");
        for (int i = 0; notes != null && i < notes.length(); i++) line(notes.optString(i));
        if (!r.optBoolean("screen_mapped")) line("⚠ No screen positions (base came from a JSON layout): follow the text.");
        for (int i = 0; i < attackSteps.length(); i++) {
            JSONObject s = attackSteps.optJSONObject(i);
            line(String.format(Locale.US, "[%3ds] %s%s · %s", s.optInt("t"),
                    s.optInt("count", 1) > 1 ? s.optInt("count") + "× " : "", s.optString("unit"), s.optString("note")));
        }
        if (!guideMode.isEmpty()) endGuide(null);
        ensureMarkers();
        markers.setSteps(attackSteps);
        markers.setElapsed(-1);
        tts.speak("Attack plan ready. Deploy your first unit.", TextToSpeech.QUEUE_FLUSH, null, "atk");
        ui.removeCallbacks(ticker);
        ui.post(ticker);
    }

    private void startTimer(String why) {
        attackStart = android.os.SystemClock.uptimeMillis();
        status.setText("⏱ Timer started (" + why + ")");
    }

    private void tick() {
        if (!attacking) return;
        float el = attackStart < 0 ? -1 : (android.os.SystemClock.uptimeMillis() - attackStart) / 1000f;
        markers.setElapsed(el);
        int n = attackSteps.length();
        int firstT = n > 0 ? attackSteps.optJSONObject(0).optInt("t") : 0;
        StringBuilder now = new StringBuilder();
        JSONObject next = null;
        int lastNow = -1;
        for (int i = 0; i < n; i++) {
            JSONObject s = attackSteps.optJSONObject(i);
            int t = s.optInt("t");
            if (MarkerView.isNow(t, el, firstT)) {
                if (now.length() > 0) now.append(" + ");
                now.append(s.optInt("count", 1) > 1 ? s.optInt("count") + "× " : "").append(s.optString("unit").replace(" Spell", ""));
                lastNow = i;
            } else if (next == null && (el < 0 ? t > firstT + 1 : t > el)) {
                next = s;
            }
        }
        if (el >= 0 && lastNow > spoken) {  // announce each new step once
            spoken = lastNow;
            tts.speak("Deploy " + now, TextToSpeech.QUEUE_FLUSH, null, "step" + lastNow);
        }
        String clock = el < 0 ? "waiting for first drop" : String.format(Locale.US, "%d:%02d", (int) el / 60, (int) el % 60);
        String nxt = next == null ? "" : "\nNEXT " + (el < 0 ? "" : "in " + Math.max(0, Math.round(next.optInt("t") - el)) + "s: ")
                + next.optString("unit").replace(" Spell", "");
        status.setText("⏱ " + clock + "\nNOW: " + (now.length() > 0 ? now : "—") + nxt);
        int lastT = n > 0 ? attackSteps.optJSONObject(n - 1).optInt("t") : 0;
        if (el > lastT + MarkerView.NOW_WINDOW + 4) {
            stopAttack("✔ Attack plan finished. Good luck!");
            return;
        }
        ui.postDelayed(ticker, 250);
    }

    private void stopAttack(String msg) {
        attacking = false;
        ui.removeCallbacks(ticker);
        if (markers != null) {
            try { wm.removeView(markers); } catch (Exception ignored) {}
            markers = null;
        }
        attackBtn.setText("⚔  START ATTACK");
        status.setText(msg);
        status.setTextColor(Color.rgb(34, 197, 94));
    }

    private static String counts(JSONObject o, boolean spells) throws Exception {
        StringBuilder b = new StringBuilder();
        Iterator<String> it = o.keys();
        while (it.hasNext()) {
            String k = it.next();
            if (b.length() > 0) b.append(", ");
            b.append(o.getInt(k)).append("× ").append(spells ? k.replace(" Spell", "") : k);
        }
        return b.toString();
    }
}
