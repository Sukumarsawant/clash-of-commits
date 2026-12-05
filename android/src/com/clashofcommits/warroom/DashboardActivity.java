package com.clashofcommits.warroom;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;

/**
 * War Discussion Room: the agent team at work. Who is on the team, what each one said, what the critics rejected and why,
 * the conversation in order (rounds, proposals, critiques, verdicts), and a history of past runs to look back at.
 * Same look as the setup screen and the overlay: black surface, thin light borders, zinc text, amber accents.
 * Read-only: it only reads the PC's /events (live), /sessions and /sessions/{id} (history).
 */
public class DashboardActivity extends Activity {
    private static final int FIELD = Color.rgb(28, 28, 31);
    private static final int MUTED = Color.rgb(161, 161, 170);
    private static final int TEXT = Color.rgb(228, 228, 231);
    private static final int AMBER = Color.rgb(245, 185, 66);
    private static final int RED = Color.rgb(239, 68, 68);

    // who is on each team and what they do (the order they speak in)
    private static final String[][] BATTLE = {
            {"Scout", "Reads the enemy base from the screenshot"},
            {"Scout Critic", "Checks the reading, asks for a second look"},
            {"Tactician", "Builds attack plans for this base"},
            {"Critic", "Rejects weak or rule-breaking plans"},
            {"Reviewer", "Writes the final briefing"}};
    private static final String[][] VILLAGE = {
            {"Architect", "Places every building, checks coverage"},
            {"Economist", "Loot, builders, lab, war timing: the upgrade queue"},
            {"Chief Reviewer", "Verifies the schedule against the rules and the war"}};

    private final Handler ui = new Handler(Looper.getMainLooper());
    private LinearLayout content;
    private TextView liveStatus;
    private Button tabLive, tabHistory, filterAll, filterCritic;
    private final List<JSONObject> events = new ArrayList<>();
    private boolean live = true, criticOnly = false, running = false, historyView = false;
    private String sessionTitle = "";
    private int after = 0;
    private long lastNew = 0;
    private boolean polling = true;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.BLACK);
        int pad = dp(16);
        root.setPadding(pad, pad, pad, 0);

        LinearLayout head = new LinearLayout(this);
        head.setGravity(Gravity.CENTER_VERTICAL);
        ImageView logo = new ImageView(this);
        logo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        logo.setPadding(dp(3), dp(3), dp(3), dp(3));
        GradientDrawable ring = new GradientDrawable();
        ring.setShape(GradientDrawable.OVAL);
        ring.setColor(Color.rgb(245, 185, 66));
        ring.setStroke(dp(2), Color.argb(90, 255, 255, 255));
        logo.setBackground(ring);
        logo.setOutlineProvider(ViewOutlineProvider.BACKGROUND);
        logo.setClipToOutline(true);
        try (java.io.InputStream in = getAssets().open("wizard1.png")) {
            logo.setImageBitmap(android.graphics.BitmapFactory.decodeStream(in));
        } catch (Exception ignored) {
        }
        head.addView(logo, new LinearLayout.LayoutParams(dp(40), dp(40)));
        LinearLayout titles = new LinearLayout(this);
        titles.setOrientation(LinearLayout.VERTICAL);
        titles.setPadding(dp(12), 0, 0, 0);
        TextView title = text("War Discussion Room", 20, Color.WHITE, true);
        liveStatus = text("Connecting…", 12, MUTED, false);
        liveStatus.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        titles.addView(title);
        titles.addView(liveStatus);
        head.addView(titles, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        Button close = pill("Close", false);
        close.setOnClickListener(v -> finish());
        head.addView(close);
        root.addView(head);

        LinearLayout tabs = new LinearLayout(this);
        tabLive = pill("Live", true);
        tabHistory = pill("History", false);
        tabLive.setOnClickListener(v -> showLive());
        tabHistory.setOnClickListener(v -> showHistory());
        tabs.addView(tabLive);
        tabs.addView(tabHistory);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        tlp.setMargins(0, dp(14), 0, dp(8));
        root.addView(tabs, tlp);

        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        ScrollView sv = new ScrollView(this);
        sv.addView(content);
        root.addView(sv, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        setContentView(root);
        render();
        poll();
    }

    @Override
    protected void onDestroy() {
        polling = false;
        super.onDestroy();
    }

    // ---------- data ----------

    /** Live: ask the PC for new events every 1.5 s (the same feed the overlay's progress line uses). */
    private void poll() {
        new Thread(() -> {
            while (polling) {
                if (live) {
                    try {
                        String base = Api.base(this);
                        JSONObject r = Api.get(base + "/events?after=" + after, 5000);
                        int next = r.optInt("next", after);
                        JSONArray arr = r.optJSONArray("events");
                        boolean run = r.optBoolean("running");
                        ui.post(() -> onEvents(arr, next, run));
                    } catch (Exception e) {
                        ui.post(() -> liveStatus.setText("Backend offline: start it on the PC"));
                    }
                }
                try { Thread.sleep(1500); } catch (InterruptedException ex) { return; }
            }
        }).start();
    }

    private void onEvents(JSONArray arr, int next, boolean run) {
        if (!live) return;
        if (next < after) {   // a new run started on the PC: its history was reset
            events.clear();
            after = 0;
            return;          // the next poll fetches the new run from the start
        }
        boolean changed = running != run;
        running = run;
        for (int i = 0; arr != null && i < arr.length(); i++) {
            events.add(arr.optJSONObject(i));
            changed = true;
            lastNew = System.currentTimeMillis();
        }
        after = next;
        liveStatus.setText(run ? "Live · agents are working" : events.isEmpty() ? "Live · waiting for a run" : "Live · last run finished");
        if (changed) render();
    }

    private void showLive() {
        live = true;
        historyView = false;
        sessionTitle = "";
        events.clear();
        after = 0;
        tabLive.setBackground(pillBg(true));
        tabLive.setTextColor(Color.BLACK);
        tabHistory.setBackground(pillBg(false));
        tabHistory.setTextColor(Color.WHITE);
        render();
    }

    private void showHistory() {
        live = false;
        historyView = true;
        tabHistory.setBackground(pillBg(true));
        tabHistory.setTextColor(Color.BLACK);
        tabLive.setBackground(pillBg(false));
        tabLive.setTextColor(Color.WHITE);
        liveStatus.setText("History · loading…");
        content.removeAllViews();
        new Thread(() -> {
            try {
                JSONObject r = Api.get(Api.base(this) + "/sessions?limit=30", 8000);
                JSONArray list = r.optJSONArray("sessions");
                ui.post(() -> renderHistory(list));
            } catch (Exception e) {
                ui.post(() -> liveStatus.setText("Could not load history: " + e.getMessage()));
            }
        }).start();
    }

    private void openSession(int id, String title) {
        liveStatus.setText("Loading run #" + id + "…");
        new Thread(() -> {
            try {
                JSONObject s = Api.get(Api.base(this) + "/sessions/" + id, 8000);
                JSONArray arr = s.optJSONArray("events");
                ui.post(() -> {
                    events.clear();
                    for (int i = 0; arr != null && i < arr.length(); i++) events.add(arr.optJSONObject(i));
                    sessionTitle = title;
                    historyView = false;       // show the conversation of that run (static)
                    live = false;
                    running = false;
                    liveStatus.setText("Looking back · " + title);
                    render();
                });
            } catch (Exception e) {
                ui.post(() -> liveStatus.setText("Could not load the run: " + e.getMessage()));
            }
        }).start();
    }

    // ---------- views ----------

    private void render() {
        content.removeAllViews();
        // team
        String[][] team = isVillage() ? VILLAGE : BATTLE;
        content.addView(label("Agents"));
        LinearLayout row = null;
        for (int i = 0; i < team.length; i++) {
            if (i % 2 == 0) {
                row = new LinearLayout(this);
                row.setWeightSum(2);
                content.addView(row, matchWrap());
            }
            row.addView(agentCard(team[i][0], team[i][1]), cardLp(i % 2 == 0));
        }
        // verdict
        JSONObject verdict = lastOfType("verdict");
        content.addView(label("Verdict"));
        content.addView(card(verdict == null ? "No verdict yet. Run a scout or an upgrade plan."
                : verdict.optString("content"), verdict == null ? MUTED : TEXT, verdict != null && verdict.optBoolean("rejected")));
        int rej = 0, rounds = 0;
        for (JSONObject e : events) {
            if (e.optBoolean("rejected")) rej++;
            rounds = Math.max(rounds, e.optInt("round"));
        }
        if (!events.isEmpty()) {
            content.addView(text(events.size() + " messages · " + rej + " rejection" + (rej == 1 ? "" : "s")
                    + " · " + Math.max(1, rounds) + " round" + (rounds > 1 ? "s" : "") + " · "
                    + tokens() + " tokens", 11, MUTED, false));
        }
        // conversation
        content.addView(label("Conversation"));
        LinearLayout filters = new LinearLayout(this);
        filterAll = pill("All", !criticOnly);
        filterCritic = pill("Critiques & verdicts", criticOnly);
        filterAll.setOnClickListener(v -> { criticOnly = false; render(); });
        filterCritic.setOnClickListener(v -> { criticOnly = true; render(); });
        filters.addView(filterAll);
        filters.addView(filterCritic);
        content.addView(filters, matchWrap());
        if (events.isEmpty()) {
            content.addView(card("Nothing yet. When agents talk, every message shows up here, in order.", MUTED, false));
        }
        int prevRound = -1;
        for (JSONObject e : events) {
            String type = e.optString("type");
            if (criticOnly && !("critique".equals(type) || "verdict".equals(type))) continue;
            int rd = e.optInt("round");
            if (rd > 0 && rd != prevRound && prevRound >= 0) content.addView(roundDivider(rd));
            if (rd > 0) prevRound = rd;
            content.addView(message(e));
        }
        content.addView(new View(this), new LinearLayout.LayoutParams(1, dp(24)));
    }

    private void renderHistory(JSONArray list) {
        content.removeAllViews();
        liveStatus.setText("History · " + (list == null ? 0 : list.length()) + " past run(s)");
        content.addView(label("Past runs"));
        if (list == null || list.length() == 0) {
            content.addView(card("No past runs yet. Every scout and upgrade plan is kept here.", MUTED, false));
            return;
        }
        SimpleDateFormat f = new SimpleDateFormat("dd MMM HH:mm", Locale.US);
        for (int i = 0; i < list.length(); i++) {
            JSONObject s = list.optJSONObject(i);
            LinearLayout c = boxed();
            String when = f.format(new Date((long) (s.optDouble("ts") * 1000)));
            c.addView(text(s.optString("title"), 13, Color.WHITE, true));
            JSONObject agents = s.optJSONObject("agents");
            int msgs = 0, rej = 0;
            StringBuilder who = new StringBuilder();
            for (Iterator<String> it = agents == null ? new ArrayList<String>().iterator() : agents.keys(); it.hasNext(); ) {
                String a = it.next();
                JSONObject st = agents.optJSONObject(a);
                msgs += st.optInt("messages");
                rej += st.optInt("rejected");
                if (!"System".equals(a)) who.append(who.length() > 0 ? ", " : "").append(a);
            }
            c.addView(text(("battle".equals(s.optString("kind")) ? "Attack plan" : "Village plan") + " · " + when
                    + " · " + msgs + " messages · " + rej + " rejected", 11, MUTED, false));
            c.addView(text(who.toString(), 11, MUTED, false));
            int id = s.optInt("id");
            String title = s.optString("title");
            c.setOnClickListener(v -> openSession(id, title));
            LinearLayout.LayoutParams lp = matchWrap();
            lp.setMargins(0, 0, 0, dp(6));
            content.addView(c, lp);
        }
    }

    private View agentCard(String name, String role) {
        int n = 0, rej = 0;
        long lastTs = 0;
        for (JSONObject e : events) {
            if (name.equals(e.optString("agent"))) {
                n++;
                if (e.optBoolean("rejected")) rej++;
            }
        }
        boolean active = live && running && !events.isEmpty() && name.equals(events.get(events.size() - 1).optString("agent"));
        LinearLayout c = boxed();
        LinearLayout top = new LinearLayout(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        View dot = new View(this);
        GradientDrawable d = new GradientDrawable();
        d.setShape(GradientDrawable.OVAL);
        d.setColor(active ? AMBER : n > 0 ? Color.WHITE : Color.rgb(63, 63, 70));
        dot.setBackground(d);
        top.addView(dot, new LinearLayout.LayoutParams(dp(8), dp(8)));
        TextView nm = text(name, 13, Color.WHITE, true);
        nm.setPadding(dp(8), 0, 0, 0);
        top.addView(nm);
        c.addView(top);
        c.addView(text(role, 11, MUTED, false));
        c.addView(text(n == 0 ? "No messages yet" : n + " message" + (n == 1 ? "" : "s")
                + (rej > 0 ? " · " + rej + " rejected" : ""), 11, rej > 0 ? RED : TEXT, false));
        return c;
    }

    private View message(JSONObject e) {
        String agent = e.optString("agent"), type = e.optString("type");
        boolean rejected = e.optBoolean("rejected"), system = "System".equals(agent);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(system ? Color.BLACK : FIELD);
        bg.setCornerRadius(dp(8));
        int edge = rejected ? Color.argb(200, 239, 68, 68)
                : ("critique".equals(type) ? Color.argb(150, 245, 185, 66)
                : ("verdict".equals(type) ? Color.argb(120, 255, 255, 255) : Color.argb(40, 255, 255, 255)));
        bg.setStroke(Math.max(1, dp(1)), system ? Color.argb(20, 255, 255, 255) : edge);
        box.setBackground(bg);
        box.setPadding(dp(10), dp(8), dp(10), dp(8));
        LinearLayout meta = new LinearLayout(this);
        meta.setGravity(Gravity.CENTER_VERTICAL);
        TextView who = text(agent, 12, system ? MUTED : Color.WHITE, true);
        meta.addView(who);
        TextView chip = text(type.toUpperCase(Locale.US) + (rejected ? " · REJECTED" : ""), 9, rejected ? RED : MUTED, true);
        chip.setPadding(dp(8), 0, 0, 0);
        meta.addView(chip);
        View sp = new View(this);
        meta.addView(sp, new LinearLayout.LayoutParams(0, 1, 1));
        if (e.optInt("round") > 0) meta.addView(text("R" + e.optInt("round"), 10, MUTED, false));
        box.addView(meta);
        TextView body = text(e.optString("content"), 12, system ? MUTED : TEXT, false);
        body.setPadding(0, dp(3), 0, 0);
        box.addView(body);
        LinearLayout.LayoutParams lp = matchWrap();
        lp.setMargins("critique".equals(type) || "verdict".equals(type) ? dp(14) : 0, 0, 0, dp(6));
        box.setLayoutParams(lp);
        return box;
    }

    private View roundDivider(int round) {
        TextView t = text("ROUND " + round + ": the Tactician revises after the critique", 10, MUTED, true);
        t.setGravity(Gravity.CENTER);
        t.setPadding(0, dp(6), 0, dp(10));
        return t;
    }

    // ---------- helpers ----------

    private boolean isVillage() {
        for (JSONObject e : events) {
            if ("village".equals(e.optString("mode")) && !"System".equals(e.optString("agent"))) return true;
            if ("battle".equals(e.optString("mode")) && !"System".equals(e.optString("agent"))) return false;
        }
        return false;
    }

    private JSONObject lastOfType(String type) {
        for (int i = events.size() - 1; i >= 0; i--) if (type.equals(events.get(i).optString("type"))) return events.get(i);
        return null;
    }

    private int tokens() {
        int t = 0;
        for (JSONObject e : events) t = Math.max(t, e.optInt("tokens"));
        return t;
    }

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private TextView text(String s, int sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private TextView label(String s) {
        TextView t = text(s.toUpperCase(Locale.US), 10, MUTED, true);
        t.setLetterSpacing(0.12f);
        t.setPadding(0, dp(16), 0, dp(6));
        return t;
    }

    private LinearLayout boxed() {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        GradientDrawable d = new GradientDrawable();
        d.setColor(FIELD);
        d.setCornerRadius(dp(8));
        d.setStroke(Math.max(1, dp(1)), Color.argb(46, 255, 255, 255));
        c.setBackground(d);
        c.setPadding(dp(10), dp(8), dp(10), dp(8));
        return c;
    }

    private View card(String s, int color, boolean rejected) {
        LinearLayout c = boxed();
        if (rejected) {
            GradientDrawable d = (GradientDrawable) c.getBackground();
            d.setStroke(Math.max(1, dp(1)), Color.argb(200, 239, 68, 68));
        }
        c.addView(text(s, 12, color, false));
        c.setLayoutParams(matchWrap());
        return c;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
    }

    private LinearLayout.LayoutParams cardLp(boolean left) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1);
        lp.setMargins(left ? 0 : dp(3), 0, left ? dp(3) : 0, dp(6));
        return lp;
    }

    private GradientDrawable pillBg(boolean on) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(on ? Color.WHITE : FIELD);
        d.setCornerRadius(dp(16));
        if (!on) d.setStroke(Math.max(1, dp(1)), Color.argb(46, 255, 255, 255));
        return d;
    }

    private Button pill(String s, boolean on) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextColor(on ? Color.BLACK : Color.WHITE);
        b.setBackground(pillBg(on));
        b.setMinWidth(0);
        b.setMinHeight(0);
        b.setMinimumHeight(dp(32));
        b.setPadding(dp(14), 0, dp(14), 0);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(32));
        lp.setMargins(0, 0, dp(6), 0);
        b.setLayoutParams(lp);
        return b;
    }
}
