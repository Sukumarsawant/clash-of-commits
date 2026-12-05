package com.clashofcommits.warroom;

import android.annotation.SuppressLint;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.WindowManager;
import android.view.animation.DecelerateInterpolator;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Runs in the background (foreground service) and draws a low-opacity black overlay over Clash of Clans.
 * An always-visible pill sits at the bottom-left: tapping it toggles the sidebar open/closed with
 * active/inactive animation. Nothing is ever sent to the game.
 */
public class OverlayService extends Service {
    static final String ACTION_SHOW = "show";
    static final String ACTION_SCOUT = "scout";
    static final String ACTION_ATTACK = "attack";
    private static final long AUTO_START_MS = 35_000;   // no first drop seen by then: start the clock anyway
    private static final long MAX_ATTACK_MS = 240_000;  // 30 s countdown + 3 min battle: then it is over for sure
    private long planAt = -1;
    private static final String CHANNEL = "warroom";
    private static final String ALERTS = "warroom-alerts";

    private WindowManager wm;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private LinearLayout panel, contentBox;
    private FrameLayout bubble;
    private ImageView bubbleImage;
    private Bitmap wizard1Bmp, wizard2Bmp;
    private TextView bubbleFallback, status, log;
    private ScrollView logScroll;
    private Button scoutBtn, attackBtn, rescoutBtn, defenseBtn, nextBtn, backBtn;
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
    // corner fitting
    private CornerView fit;
    private Runnable afterFit;
    private float[] corners;               // last locked village corners (screen fractions)
    private boolean cornerGrid = false;    // the current plan's tiles are on the fitted-corner grid
    private final Runnable ticker = this::tick;
    private WindowManager.LayoutParams panelLp, bubbleLp;
    private boolean expanded = false, busy = false;
    private TextToSpeech tts;

    @Override
    public IBinder onBind(Intent i) { return null; }

    @Override
    public void onCreate() {
        super.onCreate();
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "Vizzard overlay", NotificationManager.IMPORTANCE_LOW));
        nm.createNotificationChannel(new NotificationChannel(ALERTS, "Vizzard reminders", NotificationManager.IMPORTANCE_DEFAULT));
        tts = new TextToSpeech(this, s -> { if (s == TextToSpeech.SUCCESS) tts.setLanguage(Locale.US); });
        buildViews();
        showGuides(guidesOn());
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(this, CHANNEL)
                .setContentTitle("Vizzard overlay is running")
                .setContentText("Tap to change settings")
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentIntent(open)
                .build();
        startForeground(1, n);
        applyAlpha();
        // test hook: `adb shell am start-foreground-service -a scout -n <pkg>/.OverlayService` = pressing SCOUT
        if (intent != null && ACTION_SCOUT.equals(intent.getAction())) {
            setPanelOpen(true, true);
            ui.postDelayed(this::scout, 800);
        }
        if (intent != null && ACTION_ATTACK.equals(intent.getAction())) {  // test hook: = pressing START ATTACK
            setPanelOpen(true, false);
            ui.postDelayed(this::startAttack, 800);
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        remindersOn = false;
        ui.removeCallbacks(ticker);
        if (markers != null) try { wm.removeView(markers); } catch (Exception ignored) {}
        if (fit != null) try { wm.removeView(fit); } catch (Exception ignored) {}
        showGuides(false);
        try { wm.removeView(panel); } catch (Exception ignored) {}
        try { wm.removeView(bubble); } catch (Exception ignored) {}
        if (tts != null) tts.shutdown();
        super.onDestroy();
    }

    // ---------- views ----------

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    private WindowManager.LayoutParams params(int w, int h, int x, int y, int gravity) {
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(w, h,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                // not focusable: the game keeps the keyboard/touch focus; touches outside the panel go to the game
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT);
        lp.gravity = gravity;
        lp.x = x;
        lp.y = y;
        return lp;
    }

    private GradientDrawable bg(int color, int radius) {
        return bgStroke(color, radius, 0);
    }

    private GradientDrawable bgStroke(int color, int radius, int strokeColor) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radius));
        if (strokeColor != 0) d.setStroke(Math.max(1, dp(1)), strokeColor);
        return d;
    }

    private GuideView guides;  // fixed yellow corner marks, toggled by the ⌖ button

    private boolean guidesOn() { return Api.guidesOn(this); }  // on by default: shown while scouting, attacking and laying out

    private void toggleGuides(Button b) {
        boolean on = !guidesOn();
        Api.prefs(this).edit().putBoolean("guides", on).apply();
        b.setTextColor(on ? Color.rgb(250, 204, 21) : Color.WHITE);
        showGuides(on);
        status.setText(on ? "Corner guides on: move your view so the village corners sit in the yellow marks. Marks off? Long-press ⌖ to drag them onto your corners."
                : "Corner guides off.");
    }

    private void showGuides(boolean on) {
        if (!on) {
            if (guides != null) try { wm.removeView(guides); } catch (Exception ignored) {}
            guides = null;
            return;
        }
        if (guides != null) return;
        guides = new GuideView(this, CornerView.saved(this));
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        wm.addView(guides, lp);
    }

    /** Say what an icon button does: on mouse hover (emulator) or long press (phone). */
    private void tip(View v, String text) {
        v.setContentDescription(text);
        final CharSequence[] before = new CharSequence[1];
        v.setOnHoverListener((view, e) -> {
            if (e.getAction() == MotionEvent.ACTION_HOVER_ENTER) {
                before[0] = status.getText();
                status.setText(text);
            } else if (e.getAction() == MotionEvent.ACTION_HOVER_EXIT && text.contentEquals(status.getText())) {
                status.setText(before[0]);
            }
            return false;
        });
        v.setOnLongClickListener(view -> { status.setText(text); return true; });
    }

    /** The round logo pill: a true circle with a black ring (not a rounded square). */
    private GradientDrawable pillBackground(int fill) {
        GradientDrawable d = new GradientDrawable();
        d.setShape(GradientDrawable.OVAL);
        d.setColor(fill);
        d.setStroke(Math.max(2, dp(3)), Color.BLACK);
        return d;
    }

    private Button small(String s) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTextColor(Color.WHITE);
        b.setBackground(bgStroke(Color.argb(150, 0, 0, 0), 6, Color.argb(32, 255, 255, 255)));
        b.setMinWidth(0);
        b.setMinHeight(0);
        b.setMinimumWidth(dp(30));
        b.setMinimumHeight(dp(28));
        b.setPadding(dp(7), dp(2), dp(7), dp(2));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(28));
        lp.setMargins(dp(3), 0, 0, 0);
        b.setLayoutParams(lp);
        return b;
    }

    private Bitmap loadAssetBitmap(String name) {
        try (java.io.InputStream in = getAssets().open(name)) {
            return BitmapFactory.decodeStream(in);
        } catch (Exception ignored) {
            return null;
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private void buildViews() {
        // always-visible bottom-left pill: #F5B942 background with full-size wizard1 (non-active) / wizard2 (active)
        wizard1Bmp = loadAssetBitmap("wizard1.png");
        wizard2Bmp = loadAssetBitmap("wizard2.png");

        bubble = new FrameLayout(this);
        bubble.setOutlineProvider(ViewOutlineProvider.BACKGROUND);
        bubble.setClipToOutline(true);

        bubbleImage = new ImageView(this);
        bubbleImage.setScaleType(ImageView.ScaleType.FIT_CENTER);  // the whole round logo, never cropped square
        bubbleImage.setPadding(dp(3), dp(3), dp(3), dp(3));
        bubble.addView(bubbleImage, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        bubbleFallback = new TextView(this);
        bubbleFallback.setText("⚔");
        bubbleFallback.setTextSize(20);
        bubbleFallback.setGravity(Gravity.CENTER);
        bubbleFallback.setTextColor(Color.BLACK);
        bubbleFallback.setVisibility(wizard1Bmp != null ? View.GONE : View.VISIBLE);
        bubble.addView(bubbleFallback, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        bubbleLp = params(dp(50), dp(50), dp(12), dp(14), Gravity.BOTTOM | Gravity.START);

        // expanded sidebar panel: pure black low-opacity surface with crisp 1dp border (no minimize button)
        panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(10), dp(8), dp(10), dp(10));
        panel.setBackground(bgStroke(Color.argb(190, 0, 0, 0), 12, Color.argb(38, 255, 255, 255)));
        panel.setVisibility(View.GONE);

        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText("Vizzard");
        title.setSingleLine(true);
        title.setTextColor(Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextSize(14);
        header.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        rescoutBtn = small("↻");  // subtle re-scout button after SCOUT button hides
        rescoutBtn.setVisibility(View.GONE);
        rescoutBtn.setOnClickListener(v -> { if (!busy && !attacking) scout(); });
        header.addView(rescoutBtn);
        Button dashBtn = small("▤");   // opens the War Discussion Room (agents, critiques, history) in the app
        dashBtn.setOnClickListener(v -> {
            Intent i = new Intent(this, DashboardActivity.class);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        });
        header.addView(dashBtn);
        Button eye = small("◎");
        eye.setOnClickListener(v -> toggleBuildingOverlay());
        Button guideBtn = small("⌖");
        guideBtn.setOnClickListener(v -> toggleGuides(guideBtn));
        guideBtn.setTextColor(guidesOn() ? Color.rgb(250, 204, 21) : Color.WHITE);
        Button fade = small("◐");
        fade.setOnClickListener(v -> cycleAlpha());
        Button min = small("—");
        min.setOnClickListener(v -> setPanelOpen(false, true));
        Button close = small("✕");
        close.setOnClickListener(v -> stopSelf());
        tip(rescoutBtn, "Scout the base again");
        tip(eye, "Show / hide the building markers");
        tip(dashBtn, "War Discussion Room: the agents' conversation, critiques and past runs");
        tip(guideBtn, "Corner guides on / off. Long-press to drag the 4 marks onto your village corners (saved).");
        guideBtn.setOnLongClickListener(v -> {
            if (fit == null && !busy) showFit(null);   // drag the 4 corners, then LOCK CORNERS: they become the guides
            return true;
        });
        tip(fade, "Change the panel's transparency");
        tip(min, "Minimize to the round button");
        tip(close, "Close the overlay");
        header.addView(eye);
        header.addView(guideBtn);
        header.addView(fade);
        header.addView(min);
        header.addView(close);
        panel.addView(header);

        status = new TextView(this);
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        status.setTextSize(11);
        status.setPadding(0, dp(3), 0, dp(2));
        status.setText("Open the enemy base, zoom fully out, then SCOUT.");
        panel.addView(status);

        tagField = field("Your player tag, e.g. #8U0C2C82L", Api.prefs(this).getString("tag", ""));
        enemyField = field("Enemy tag (optional)", Api.prefs(this).getString("enemy", ""));
        panel.addView(tagField);
        panel.addView(enemyField);

        scoutBtn = new Button(this);
        scoutBtn.setText("SCOUT THIS BASE");
        scoutBtn.setAllCaps(false);
        scoutBtn.setTypeface(Typeface.DEFAULT_BOLD);
        scoutBtn.setTextColor(Color.BLACK);
        scoutBtn.setBackground(bg(Color.WHITE, 8));
        scoutBtn.setOnClickListener(v -> { if (busy && !attacking) cancelScout(); else scout(); });
        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(38));
        blp.setMargins(0, dp(6), 0, dp(5));
        panel.addView(scoutBtn, blp);

        attackBtn = new Button(this);
        attackBtn.setText("START ATTACK");
        attackBtn.setAllCaps(false);
        attackBtn.setTypeface(Typeface.DEFAULT_BOLD);
        attackBtn.setTextColor(Color.BLACK);
        attackBtn.setBackground(bgStroke(Color.rgb(245, 185, 66), 8, Color.argb(60, 255, 255, 255)));  // the pill's amber
        attackBtn.setOnClickListener(v -> {
            if (fit != null) lockFit();
            else if (attacking) stopAttack("Attack stopped.");
            else startAttack();
        });
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(36));
        alp.setMargins(0, 0, 0, dp(6));
        panel.addView(attackBtn, alp);

        defenseBtn = new Button(this);
        defenseBtn.setText("DEFENSE  ▾");
        defenseBtn.setAllCaps(false);
        defenseBtn.setTypeface(Typeface.DEFAULT_BOLD);
        defenseBtn.setTextColor(Color.WHITE);
        defenseBtn.setBackground(bgStroke(Color.argb(150, 0, 0, 0), 8, Color.argb(60, 255, 255, 255)));
        defenseBtn.setOnClickListener(v -> toggleDefenseMenu());
        LinearLayout.LayoutParams dlp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(36));
        dlp.setMargins(0, 0, 0, dp(5));
        panel.addView(defenseBtn, dlp);

        defenseMenu = new LinearLayout(this);
        defenseMenu.setOrientation(LinearLayout.VERTICAL);
        LinearLayout r1 = new LinearLayout(this);
        r1.addView(menuButton("Upgrade Suggestions", true, v -> startDefense()));
        r1.addView(menuButton("Layout Overlay", false, v -> layoutOverlay()));
        defenseMenu.addView(r1);
        LinearLayout r2 = new LinearLayout(this);
        r2.addView(menuButton("Scout My Village", false, v -> startSelfScout()));
        LinearLayout.LayoutParams r2lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        r2lp.setMargins(0, dp(4), 0, 0);
        defenseMenu.addView(r2, r2lp);
        defenseMenu.setVisibility(View.GONE);
        LinearLayout.LayoutParams mlp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        mlp.setMargins(0, 0, 0, dp(6));
        panel.addView(defenseMenu, mlp);

        guideRow = new LinearLayout(this);
        backBtn = menuButton("BACK", false, v -> guideBack());
        nextBtn = menuButton("NEXT", true, v -> guideNext());
        guideRow.addView(backBtn);
        guideRow.addView(nextBtn);
        guideRow.addView(menuButton("END", false, v -> endGuide("Guide ended.")));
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

        contentBox = new LinearLayout(this);
        contentBox.setOrientation(LinearLayout.VERTICAL);

        log = new TextView(this);
        log.setTextColor(Color.rgb(212, 212, 216));
        log.setTextSize(10.5f);
        log.setTypeface(Typeface.MONOSPACE);
        contentBox.addView(log);

        logScroll = new ScrollView(this);
        logScroll.addView(contentBox);
        panel.addView(logScroll, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(240)));

        panelLp = params(dp(345), WindowManager.LayoutParams.WRAP_CONTENT, dp(10), dp(10), Gravity.TOP | Gravity.START);
        panelLp.flags |= WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH;
        layoutForScreen(false);

        View.OnTouchListener bubbleTouch = new View.OnTouchListener() {
            int sx, sy;
            float tx, ty;
            boolean moved;

            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getAction()) {
                    case MotionEvent.ACTION_DOWN:
                        sx = bubbleLp.x; sy = bubbleLp.y; tx = e.getRawX(); ty = e.getRawY(); moved = false;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        int dx = (int) (e.getRawX() - tx), dy = (int) (e.getRawY() - ty);
                        if (Math.abs(dx) + Math.abs(dy) > dp(6)) moved = true;
                        bubbleLp.x = Math.max(0, sx + dx);
                        bubbleLp.y = Math.max(0, sy - dy);  // anchored to BOTTOM | START
                        wm.updateViewLayout(bubble, bubbleLp);
                        return true;
                    case MotionEvent.ACTION_UP:
                        if (!moved) setPanelOpen(!expanded, true);
                        return true;
                }
                return false;
            }
        };
        View.OnTouchListener panelDrag = new View.OnTouchListener() {
            int sx, sy;
            float tx, ty;

            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getAction()) {
                    case MotionEvent.ACTION_DOWN:
                        sx = panelLp.x; sy = panelLp.y; tx = e.getRawX(); ty = e.getRawY();
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        panelLp.x = sx + (int) (e.getRawX() - tx);
                        panelLp.y = sy + (int) (e.getRawY() - ty);
                        wm.updateViewLayout(panel, panelLp);
                        return true;
                }
                return false;
            }
        };
        bubble.setOnTouchListener(bubbleTouch);
        title.setOnTouchListener(panelDrag);

        wm.addView(panel, panelLp);
        wm.addView(bubble, bubbleLp);
        setPanelOpen(false, false);
    }

    /** Toggle sidebar open/closed while the bottom-left #F5B942 pill swaps wizard1 (non-active) <-> wizard2 (active). */
    private void setPanelOpen(boolean open, boolean animate) {
        if (open && scanning) scanStop = true;   // tapping the wizard while scanning = "I scrolled to the end"
        expanded = open;
        DecelerateInterpolator interp = new DecelerateInterpolator();
        int pillBg = Color.rgb(245, 185, 66);  // #F5B942

        if (open) {
            bubble.setBackground(pillBackground(pillBg));
            if (wizard2Bmp != null) {
                bubbleImage.setImageBitmap(wizard2Bmp);
                bubbleFallback.setVisibility(View.GONE);
            } else if (wizard1Bmp != null) {
                bubbleImage.setImageBitmap(wizard1Bmp);
                bubbleFallback.setVisibility(View.GONE);
            } else {
                bubbleFallback.setVisibility(View.VISIBLE);
            }
            if (animate) {
                bubble.animate().scaleX(1f).scaleY(1f).setDuration(180).setInterpolator(interp).start();
            } else {
                bubble.setScaleX(1f); bubble.setScaleY(1f);
            }
            panel.animate().cancel();
            panel.setVisibility(View.VISIBLE);
            if (animate) {
                panel.setAlpha(0f);
                panel.setTranslationX(dp(28));
                panel.animate().alpha(1f).translationX(0f).setDuration(200).setInterpolator(interp).start();
            } else {
                panel.setAlpha(1f);
                panel.setTranslationX(0f);
            }
        } else {
            bubble.setBackground(pillBackground(pillBg));
            if (wizard1Bmp != null) {
                bubbleImage.setImageBitmap(wizard1Bmp);
                bubbleFallback.setVisibility(View.GONE);
            } else {
                bubbleFallback.setVisibility(View.VISIBLE);
            }
            if (animate) {
                bubble.animate().scaleX(1f).scaleY(1f).setDuration(180).setInterpolator(interp).start();
            } else {
                bubble.setScaleX(1f); bubble.setScaleY(1f);
            }
            panel.animate().cancel();
            if (animate && panel.getVisibility() == View.VISIBLE) {
                panel.animate().alpha(0f).translationX(dp(28)).setDuration(160).setInterpolator(interp)
                        .withEndAction(() -> {
                            if (!expanded) panel.setVisibility(View.GONE);
                        }).start();
            } else {
                panel.setVisibility(View.GONE);
            }
        }
        applyAlpha();
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        layoutForScreen(true);
    }

    /** Adapt pill size, sidebar width, and scroll max height for mobile (portrait/landscape) and PC/emulator. */
    private void layoutForScreen(boolean pushToWm) {
        android.util.DisplayMetrics dm = getResources().getDisplayMetrics();
        int screenW = dm.widthPixels;
        int screenH = dm.heightPixels;
        int minSide = Math.min(screenW, screenH);

        int pillSz = Math.max(dp(44), Math.min(dp(54), Math.round(minSide * 0.11f)));
        bubbleLp.width = pillSz;
        bubbleLp.height = pillSz;
        bubbleLp.x = dp(10);
        bubbleLp.y = dp(12);

        boolean narrow = screenW < dp(500);
        int panelW = narrow
                ? Math.max(dp(240), screenW - dp(20))
                : Math.min(dp(360), Math.max(dp(280), Math.round(screenW * 0.46f)));
        panelLp.width = panelW;
        panelLp.x = narrow ? dp(10) : Math.max(dp(8), screenW - panelW - dp(10));
        panelLp.y = dp(8);

        int bottomReserve = narrow ? (pillSz + dp(24)) : dp(16);
        int chromeEstimate = dp(225);  // header, status, fields, scout, attack, defense buttons
        int scrollH = Math.max(dp(110), Math.min(dp(320), screenH - panelLp.y - bottomReserve - chromeEstimate));
        LinearLayout.LayoutParams slp = (LinearLayout.LayoutParams) logScroll.getLayoutParams();
        if (slp != null) {
            slp.height = scrollH;
            logScroll.setLayoutParams(slp);
        }

        if (pushToWm) {
            try { wm.updateViewLayout(bubble, bubbleLp); } catch (Exception ignored) {}
            try { wm.updateViewLayout(panel, panelLp); } catch (Exception ignored) {}
        }
    }

    private void applyAlpha() {
        float a = Api.prefs(this).getInt("alpha", 70) / 100f;
        panelLp.alpha = Math.max(a, 0.55f);
        bubbleLp.alpha = Math.max(a, 0.70f);
        if (guides != null) guides.setVisibility(View.VISIBLE);
        try { wm.updateViewLayout(panel, panelLp); } catch (Exception ignored) {}
        try { wm.updateViewLayout(bubble, bubbleLp); } catch (Exception ignored) {}
    }

    private void hideForCapture() {
        if (guides != null) guides.setVisibility(View.INVISIBLE);
        panelLp.alpha = 0f;
        bubbleLp.alpha = 0f;
        try { wm.updateViewLayout(panel, panelLp); } catch (Exception ignored) {}
        try { wm.updateViewLayout(bubble, bubbleLp); } catch (Exception ignored) {}
    }

    private void cycleAlpha() {
        int a = Api.prefs(this).getInt("alpha", 70);
        int next = a >= 90 ? 40 : a >= 70 ? 90 : a >= 55 ? 70 : 55;
        Api.prefs(this).edit().putInt("alpha", next).apply();
        applyAlpha();
        if (markers != null) markers.invalidate();   // the ghost base art follows the opacity too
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
        e.setTextSize(11.5f);
        e.setTextColor(Color.WHITE);
        e.setHintTextColor(Color.rgb(113, 113, 122));
        e.setBackground(bgStroke(Color.rgb(28, 28, 31), 6, Color.argb(30, 255, 255, 255)));
        e.setPadding(dp(8), dp(4), dp(8), dp(4));
        e.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(32));
        lp.setMargins(0, dp(3), 0, 0);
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

    private void clearContent() {
        contentBox.removeAllViews();
        log.setText("");
        contentBox.addView(log);
    }

    private void line(String s) {
        log.append(s + "\n");
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_DOWN));
    }

    // ---------- structured UI builders (clean black, yellow vector stars, ClashKing icon grid) ----------

    private static final class UnitItem {
        final String name, count, kind, imageUrl;
        UnitItem(String name, String count, String kind, String imageUrl) {
            this.name = name;
            this.count = count;
            this.kind = kind;
            this.imageUrl = imageUrl;
        }
    }

    private void addPlanHeader(String name, String side, String meta) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(6));
        row.setLayoutParams(lp);

        TextView title = new TextView(this);
        title.setText(name);
        title.setTextColor(Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextSize(13.5f);
        title.setSingleLine(true);
        title.setEllipsize(TextUtils.TruncateAt.END);
        row.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));

        if (side != null && !side.isEmpty()) {
            TextView badge = new TextView(this);
            badge.setText("enter " + side + (meta != null && !meta.isEmpty() ? " · " + meta : ""));
            badge.setTextColor(Color.rgb(161, 161, 170));
            badge.setTextSize(10.5f);
            row.addView(badge);
        }
        contentBox.addView(row);
    }

    private void addStarRow(double p1, double p2, double p3) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rlp.setMargins(0, 0, 0, dp(8));
        row.setLayoutParams(rlp);

        int screenW = getResources().getDisplayMetrics().widthPixels;
        boolean compact = screenW < dp(420);
        double[] vals = new double[]{p1, p2, p3};
        for (int i = 0; i < 3; i++) {
            LinearLayout card = new LinearLayout(this);
            card.setOrientation(LinearLayout.HORIZONTAL);
            card.setGravity(Gravity.CENTER_VERTICAL);
            card.setBackground(bgStroke(Color.argb(135, 0, 0, 0), 6, Color.argb(28, 255, 255, 255)));
            card.setPadding(dp(compact ? 5 : 7), dp(4), dp(compact ? 5 : 7), dp(4));

            LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1);
            if (i < 2) clp.setMargins(0, 0, dp(compact ? 3 : 5), 0);
            card.setLayoutParams(clp);

            ClashAssets.StarRowView stars = new ClashAssets.StarRowView(this, i + 1);
            card.addView(stars);

            View spacer = new View(this);
            card.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1));

            TextView pct = new TextView(this);
            pct.setText(Api.pct(vals[i]));
            pct.setTextColor(Color.rgb(250, 204, 21));
            pct.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
            pct.setTextSize(compact ? 10.5f : 11.5f);
            card.addView(pct);

            row.addView(card);
        }
        contentBox.addView(row);
    }

    /** Single clean horizontal row of full-image unit tiles with tight xN label underneath. */
    private void addUnitRow(String heading, List<UnitItem> items) {
        if (items.isEmpty()) return;
        addSectionLabel(heading);

        int tileW = Math.max(dp(48), Math.min(dp(56), (panelLp.width - dp(36)) / 5));
        int iconH = tileW - dp(6);

        HorizontalScrollView hsv = new HorizontalScrollView(this);
        hsv.setHorizontalScrollBarEnabled(false);
        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hlp.setMargins(0, 0, 0, dp(5));
        hsv.setLayoutParams(hlp);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);

        for (int i = 0; i < items.size(); i++) {
            UnitItem u = items.get(i);
            LinearLayout tile = new LinearLayout(this);
            tile.setOrientation(LinearLayout.VERTICAL);
            tile.setGravity(Gravity.CENTER_HORIZONTAL);
            tile.setBackground(bgStroke(Color.argb(140, 0, 0, 0), 6, Color.argb(26, 255, 255, 255)));
            tile.setPadding(dp(2), dp(2), dp(2), dp(3));

            LinearLayout.LayoutParams tileLp = new LinearLayout.LayoutParams(tileW, LinearLayout.LayoutParams.WRAP_CONTENT);
            if (i < items.size() - 1) tileLp.setMargins(0, 0, dp(5), 0);
            tile.setLayoutParams(tileLp);

            ImageView iv = new ImageView(this);
            iv.setScaleType(ImageView.ScaleType.FIT_CENTER);
            iv.setBackground(bg(Color.argb(95, 0, 0, 0), 4));
            iv.setLayoutParams(new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, iconH));
            if (u.imageUrl != null && !u.imageUrl.isEmpty()) {
                ClashAssets.loadUrl(iv, u.imageUrl, ui);
            } else {
                ClashAssets.loadInto(iv, u.name, u.kind, ui);
            }
            tile.addView(iv);

            TextView cnt = new TextView(this);
            cnt.setText(u.count);
            cnt.setTextColor(Color.WHITE);
            cnt.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
            cnt.setTextSize(10f);
            cnt.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            tlp.setMargins(0, dp(2), 0, 0);
            tile.addView(cnt, tlp);

            row.addView(tile);
        }

        hsv.addView(row);
        contentBox.addView(hsv);
    }

    private void addSectionLabel(String text) {
        TextView lbl = new TextView(this);
        lbl.setText(text.toUpperCase(Locale.US));
        lbl.setTextColor(Color.rgb(161, 161, 170));
        lbl.setTextSize(9.5f);
        lbl.setTypeface(Typeface.DEFAULT_BOLD);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, dp(4), 0, dp(3));
        lbl.setLayoutParams(lp);
        contentBox.addView(lbl);
    }

    private void addStepRow(int t, String kind, String unit, int count, String note, String imageUrl) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackground(bgStroke(Color.argb(125, 0, 0, 0), 6, Color.argb(22, 255, 255, 255)));
        row.setPadding(dp(6), dp(5), dp(6), dp(5));
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rlp.setMargins(0, 0, 0, dp(4));
        row.setLayoutParams(rlp);

        TextView time = new TextView(this);
        time.setText(String.format(Locale.US, "%d:%02d", t / 60, t % 60));
        time.setTextColor(Color.rgb(161, 161, 170));
        time.setTypeface(Typeface.MONOSPACE);
        time.setTextSize(10);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(dp(34), LinearLayout.LayoutParams.WRAP_CONTENT);
        row.addView(time, tlp);

        if (unit != null && !unit.isEmpty()) {
            ImageView iv = new ImageView(this);
            iv.setScaleType(ImageView.ScaleType.FIT_CENTER);
            LinearLayout.LayoutParams ilp = new LinearLayout.LayoutParams(dp(20), dp(20));
            ilp.setMargins(0, 0, dp(6), 0);
            iv.setLayoutParams(ilp);
            if (imageUrl != null && !imageUrl.isEmpty()) {
                ClashAssets.loadUrl(iv, imageUrl, ui);
            } else {
                ClashAssets.loadInto(iv, unit, kind != null ? kind : "troop", ui);
            }
            row.addView(iv);
        }

        TextView desc = new TextView(this);
        String cleanUnit = ClashAssets.stripNoise(unit);
        String prefix = (count > 1 ? count + "× " : "") + cleanUnit;
        String body = (note != null && !note.isEmpty()) ? prefix + " · " + note : prefix;
        desc.setText(body);
        desc.setTextColor(Color.rgb(228, 228, 231));
        desc.setTextSize(10.5f);
        row.addView(desc, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));

        contentBox.addView(row);
    }

    private void addInfoCard(String heading, List<String> lines) {
        if (lines.isEmpty()) return;
        addSectionLabel(heading);
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(bgStroke(Color.argb(125, 0, 0, 0), 6, Color.argb(24, 255, 255, 255)));
        card.setPadding(dp(8), dp(6), dp(8), dp(6));
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        clp.setMargins(0, 0, 0, dp(6));
        card.setLayoutParams(clp);

        for (int i = 0; i < lines.size(); i++) {
            String txt = lines.get(i);
            if (txt == null || txt.trim().isEmpty()) continue;
            TextView tv = new TextView(this);
            tv.setText(txt);
            tv.setTextColor(Color.rgb(212, 212, 216));
            tv.setTextSize(10.5f);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            if (i < lines.size() - 1) lp.setMargins(0, 0, 0, dp(3));
            tv.setLayoutParams(lp);
            card.addView(tv);
        }
        contentBox.addView(card);
    }

    private List<UnitItem> unitsFromFormatted(JSONArray arr, String fallbackKind) {
        List<UnitItem> out = new ArrayList<>();
        if (arr == null) return out;
        for (int i = 0; i < arr.length(); i++) {
            JSONObject o = arr.optJSONObject(i);
            if (o == null) continue;
            String name = o.optString("name");
            if (name.isEmpty()) continue;
            String label = o.optString("label", "x" + o.optInt("count", 1));
            String kind = o.optString("kind", fallbackKind);
            String imgUrl = o.optString("image_url", null);
            out.add(new UnitItem(name, label, kind, imgUrl));
        }
        return out;
    }

    private void renderUnitSections(JSONObject formattedUnits, JSONObject troopsObj, JSONObject spellsObj,
                                    JSONArray heroesArr, String siege) {
        List<UnitItem> troops = new ArrayList<>();
        List<UnitItem> spells = new ArrayList<>();
        List<UnitItem> heroesAndSiege = new ArrayList<>();

        if (formattedUnits != null) {
            troops.addAll(unitsFromFormatted(formattedUnits.optJSONArray("troops"), "troop"));
            spells.addAll(unitsFromFormatted(formattedUnits.optJSONArray("spells"), "spell"));
            heroesAndSiege.addAll(unitsFromFormatted(formattedUnits.optJSONArray("heroes"), "hero"));
            heroesAndSiege.addAll(unitsFromFormatted(formattedUnits.optJSONArray("siege"), "siege"));
        }

        if (troops.isEmpty() && troopsObj != null) {
            Iterator<String> it = troopsObj.keys();
            while (it.hasNext()) {
                String k = it.next();
                String defLbl = "x" + troopsObj.optInt(k, 1);
                for (ClashAssets.ParsedUnit pu : ClashAssets.splitUnitText(k, "troop", defLbl)) {
                    if ("spell".equals(pu.kind)) spells.add(new UnitItem(pu.name, pu.countLabel, pu.kind, null));
                    else if ("hero".equals(pu.kind) || "siege".equals(pu.kind))
                        heroesAndSiege.add(new UnitItem(pu.name, pu.countLabel, pu.kind, null));
                    else troops.add(new UnitItem(pu.name, pu.countLabel, pu.kind, null));
                }
            }
        }
        if (spells.isEmpty() && spellsObj != null) {
            Iterator<String> it = spellsObj.keys();
            while (it.hasNext()) {
                String k = it.next();
                String defLbl = "x" + spellsObj.optInt(k, 1);
                for (ClashAssets.ParsedUnit pu : ClashAssets.splitUnitText(k, "spell", defLbl)) {
                    spells.add(new UnitItem(pu.name, pu.countLabel, "spell", null));
                }
            }
        }
        if (heroesAndSiege.isEmpty()) {
            if (heroesArr != null) {
                for (int i = 0; i < heroesArr.length(); i++) {
                    String h = heroesArr.optString(i);
                    for (ClashAssets.ParsedUnit pu : ClashAssets.splitUnitText(h, "hero", "Hero")) {
                        heroesAndSiege.add(new UnitItem(pu.name, pu.countLabel, "hero", null));
                    }
                }
            }
            if (siege != null && !siege.isEmpty() && !"null".equals(siege)) {
                for (ClashAssets.ParsedUnit pu : ClashAssets.splitUnitText(siege, "siege", "x1")) {
                    heroesAndSiege.add(new UnitItem(pu.name, pu.countLabel, "siege", null));
                }
            }
        }

        addUnitRow("Troops", troops);
        addUnitRow("Spells", spells);
        addUnitRow("Heroes & Siege", heroesAndSiege);
    }

    // ---------- scouting ----------

    private void scout() {
        if (busy) return;
        saveFields();
        typing(false, tagField);
        busy = true;
        cancelled.set(false);
        scoutBtn.setVisibility(View.VISIBLE);
        scoutBtn.setText("CANCEL SCOUTING");
        rescoutBtn.setVisibility(View.GONE);
        attackBtn.setEnabled(false);
        clearContent();
        status.setText("Hiding overlay and taking a screenshot…");
        // the PC grabs the emulator screen: get out of the picture first
        hideForCapture();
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
        scoutBtn.setVisibility(View.VISIBLE);
        scoutBtn.setText("SCOUT THIS BASE");
        applyAlpha();
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setText("Scouting cancelled.");
        clearContent();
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
                scoutBtn.setVisibility(View.VISIBLE);
                scoutBtn.setText("SCOUT THIS BASE");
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
        scoutBtn.setVisibility(View.GONE);
        rescoutBtn.setVisibility(View.VISIBLE);
        lastRunId = r.optInt("run_id", -1);
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setText("Scouting completed. Train this army, then START ATTACK.");
        clearContent();
        try {
            JSONObject an = r.getJSONObject("analysis");
            JSONObject en = an.optJSONObject("enemy");
            String thMeta = en != null && !en.optString("name").isEmpty()
                    ? en.optString("name") + " · TH" + en.optInt("town_hall")
                    : "TH" + an.getInt("town_hall");
            JSONArray sc = r.getJSONArray("scenarios");
            if (sc.length() == 0) {
                if (!r.optString("briefing").isEmpty()) line(r.optString("briefing"));
                else line("No plan fits your army and rules.");
                return;
            }
            JSONObject best = sc.getJSONObject(0);
            addPlanHeader(best.getString("name"), best.optString("entry_side"), thMeta);
            addStarRow(best.getDouble("p1"), best.getDouble("p2"), best.getDouble("p3"));
            renderUnitSections(
                    best.optJSONObject("units"),
                    best.optJSONObject("army"),
                    best.optJSONObject("spells"),
                    best.optJSONArray("heroes"),
                    best.isNull("siege") ? null : best.optString("siege")
            );
            JSONArray dep = best.optJSONArray("deploy");
            if (dep != null && dep.length() > 0) {
                addSectionLabel("Timed Attack Plan");
                for (int k = 0; k < dep.length(); k++) {
                    JSONObject d = dep.getJSONObject(k);
                    addStepRow(d.optInt("t"), d.optString("kind"), d.optString("unit"),
                            d.optInt("count", 1), d.optString("note"), d.optString("image_url", null));
                }
            }

            // Bottom section: all dynamic model predictions & intel (nothing hardcoded)
            List<String> intel = new ArrayList<>();
            if (best.optInt("capacity_troops", 0) > 0) {
                intel.add("Capacity: " + best.optInt("housing") + "/" + best.optInt("capacity_troops")
                        + " troops · " + best.optInt("spell_housing") + "/" + best.optInt("capacity_spells") + " spells"
                        + (best.optString("style").isEmpty() ? "" : " · " + best.optString("style")));
            }
            if (!best.optString("notes").isEmpty()) {
                intel.add("Why this base: " + best.optString("notes"));
            }
            JSONObject matchup = best.optJSONObject("matchup");
            if (matchup != null && matchup.length() > 0) {
                StringBuilder mb = new StringBuilder("Troop fit: ");
                Iterator<String> mk = matchup.keys();
                boolean first = true;
                while (mk.hasNext()) {
                    String k = mk.next();
                    if (!first) mb.append(", ");
                    mb.append(k).append(" ").append(String.format(Locale.US, "%+.1f", matchup.optDouble(k, 0)));
                    first = false;
                }
                intel.add(mb.toString());
            }
            JSONObject weak = an.optJSONObject("weakest_side");
            if (an.has("air_share") || weak != null) {
                StringBuilder bb = new StringBuilder("Base: ");
                if (an.has("air_share")) bb.append("Air bias ").append(Api.pct(an.optDouble("air_share", 0)));
                if (weak != null) {
                    bb.append(" · Weakest air: ").append(weak.optString("air", "?"))
                            .append(", ground: ").append(weak.optString("ground", "?"));
                }
                if (an.has("cc")) bb.append(an.optBoolean("cc_central") ? " · Central CC" : " · Lureable CC");
                intel.add(bb.toString());
            }
            if (en != null && en.optJSONArray("heroes") != null && en.optJSONArray("heroes").length() > 0) {
                JSONArray eh = en.optJSONArray("heroes");
                StringBuilder hb = new StringBuilder("Enemy heroes: ");
                for (int i = 0; i < eh.length(); i++) {
                    JSONObject h = eh.optJSONObject(i);
                    if (h == null) continue;
                    if (i > 0) hb.append(", ");
                    hb.append(h.optString("name")).append(" ").append(h.optInt("level"));
                }
                intel.add(hb.toString());
            }
            JSONObject rep = an.optJSONObject("scout_report");
            if (rep != null) {
                StringBuilder sb = new StringBuilder("Scouting confidence: ")
                        .append(Api.pct(rep.optDouble("confidence", 1.0)));
                if (rep.optBoolean("rescouted")) sb.append(" (rescouted)");
                JSONObject miss = rep.optJSONObject("missing");
                if (miss != null && miss.length() > 0 && !rep.optBoolean("trusted_source")) {
                    sb.append(" · unseen: ");
                    Iterator<String> it = miss.keys();
                    boolean f = true;
                    while (it.hasNext()) {
                        String k = it.next();
                        if (!f) sb.append(", ");
                        sb.append(miss.optInt(k)).append("× ").append(k);
                        f = false;
                    }
                }
                intel.add(sb.toString());
            }
            JSONObject fr = r.optJSONObject("framing");
            JSONArray fw = fr == null ? null : fr.optJSONArray("warnings");
            for (int i = 0; fw != null && i < fw.length(); i++) intel.add("Capture: " + fw.getString(i));
            JSONArray bw = best.optJSONArray("warnings");
            for (int i = 0; bw != null && i < bw.length(); i++) intel.add("Warning: " + bw.getString(i));
            JSONArray iss = r.optJSONArray("issues");
            for (int i = 0; iss != null && i < iss.length(); i++) {
                JSONObject it = iss.optJSONObject(i);
                if (it != null && best.optString("id").equals(it.optString("scenario"))) {
                    intel.add("Critic (" + it.optString("severity") + "): " + it.optString("message"));
                }
            }
            JSONArray reasons = best.optJSONArray("reasons");
            for (int i = 0; reasons != null && i < Math.min(4, reasons.length()); i++) {
                intel.add("Score: " + reasons.getString(i));
            }
            if (!r.optString("briefing").isEmpty()) {
                intel.add("Briefing: " + r.optString("briefing"));
            }
            for (int i = 1; i < sc.length(); i++) {
                JSONObject o = sc.getJSONObject(i);
                intel.add("Alt " + i + ": " + o.getString("name") + " (" + o.optString("entry_side")
                        + ") · 1★ " + Api.pct(o.optDouble("p1"))
                        + " · 2★ " + Api.pct(o.optDouble("p2"))
                        + " · 3★ " + Api.pct(o.optDouble("p3")));
            }
            if (lastRunId > 0) {
                intel.add("Run #" + lastRunId + (r.optInt("tokens", 0) > 0 ? " · " + r.optInt("tokens") + " tokens" : ""));
            }
            addInfoCard("Model Predictions & Intel", intel);
        } catch (Exception e) {
            line("Could not show the result: " + e.getMessage());
        }
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_UP));
        tts.speak(r.optString("summary", "Scouting completed"), TextToSpeech.QUEUE_FLUSH, null, "scout");
    }

    // ---------- reminders: the PC re-plans your village on a timer, we just listen ----------

    private volatile boolean remindersOn = true;

    /** Every minute ask the backend for new reminders (lab idle, builder free, builder about to finish, war soon).
     *  Needs a village file (backend/.env VILLAGE_FILE, or the one picked in settings). Never touches the game. */
    private void startReminders() {
        new Thread(() -> {
            int after = 0, polls = 0;
            boolean registered = false;
            try { Thread.sleep(8000); } catch (InterruptedException e) { return; }
            while (remindersOn) {
                try {
                    {   // the PC knows which village file to use (picked in settings, else VILLAGE_FILE in backend/.env)
                        String base = Api.base(this);
                        if (!registered || polls % 10 == 0) {   // (re)send the settings every ~10 min
                            Api.post(base + "/village/watch", Api.villageBody(this), 60000);
                            registered = true;
                        }
                        JSONObject r = Api.get(base + "/village/alerts?after=" + after, 8000);
                        after = r.optInt("next", after);
                        JSONArray list = r.optJSONArray("alerts");
                        for (int i = 0; list != null && i < list.length(); i++) {
                            String text = list.getJSONObject(i).optString("text");
                            int id = list.getJSONObject(i).optInt("id");
                            ui.post(() -> remind(id, text));
                        }
                    }
                } catch (Exception ignored) {
                    registered = false;   // backend restarted or offline: register again next time
                }
                polls++;
                try { Thread.sleep(60000); } catch (InterruptedException e) { return; }
            }
        }).start();
    }

    private void remind(int id, String text) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        try {
            getSystemService(NotificationManager.class).notify(1000 + id, new Notification.Builder(this, ALERTS)
                    .setContentTitle("Vizzard reminder")
                    .setContentText(text)
                    .setStyle(new Notification.BigTextStyle().bigText(text))
                    .setSmallIcon(android.R.drawable.ic_menu_view)
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build());
        } catch (Exception ignored) {
        }
        if (!busy && !attacking && !scanning && guideMode.isEmpty()) {
            status.setTextColor(Color.rgb(245, 185, 66));
            status.setText("Reminder: " + text);
        }
        tts.speak(text, TextToSpeech.QUEUE_ADD, null, "rem" + id);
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

    private Button menuButton(String text, boolean primary, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(12);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextColor(primary ? Color.BLACK : Color.WHITE);
        b.setBackground(primary ? bg(Color.WHITE, 8) : bgStroke(Color.argb(150, 0, 0, 0), 8, Color.argb(38, 255, 255, 255)));
        b.setOnClickListener(l);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(36), 1);
        lp.setMargins(dp(2), 0, dp(2), 0);
        b.setLayoutParams(lp);
        return b;
    }

    private void toggleDefenseMenu() {
        boolean show = defenseMenu.getVisibility() != View.VISIBLE;
        defenseMenu.setVisibility(show ? View.VISIBLE : View.GONE);
        defenseBtn.setText(show ? "DEFENSE  ▴" : "DEFENSE  ▾");
        if (show) {
            status.setTextColor(Color.rgb(228, 228, 231));
            status.setText("Upgrade Suggestions: the best upgrade right now.\n"
                    + "Layout Overlay: ghost of the ideal base to build under (open a layout, zoom out).");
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
        runJobWith(path, busyText, null, null, onDone);
    }

    /** `pages` = screenshots already taken (the scroll-scan): no capture, the PC reads them all.
     *  `target` = circle this upgrade's row on a fresh screenshot. Both null = capture once, as before. */
    private void runJobWith(String path, String busyText, JSONArray pages, String target, JobDone onDone) {
        runJobBody(path, busyText, pages, target, null, onDone);
    }

    /** `custom` = a ready request body (screens already captured, e.g. the own-village scout): merged into the
     *  usual settings, no capture. */
    private void runJobBody(String path, String busyText, JSONArray pages, String target, JSONObject custom,
                            JobDone onDone) {
        if (busy || attacking) return;
        busy = true;
        saveFields();
        boolean noCapture = pages != null || custom != null;
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setText(noCapture ? busyText : "Hiding overlay and capturing your screen…");
        if (!noCapture) {
            if (markers != null) markers.setVisibility(View.INVISIBLE);
            hideForCapture();
        }
        String base = Api.base(this);
        ui.postDelayed(() -> new Thread(() -> {
            try {
                JSONObject body = Api.villageBody(this).put("background", true);
                if (custom != null) {
                    java.util.Iterator<String> it = custom.keys();
                    while (it.hasNext()) { String k = it.next(); body.put(k, custom.get(k)); }
                } else if (pages != null) {
                    body.put("image_files", pages);
                } else {
                    JSONObject cap;
                    try {
                        cap = Api.post(base + "/capture", null, 30000);
                    } finally {
                        ui.post(() -> { applyAlpha(); if (markers != null) markers.setVisibility(View.VISIBLE); });
                    }
                    String img = cap.getString("name");
                    ui.post(() -> status.setText(busyText + "\n(screenshot " + img + ")"));
                    if (target != null) body.put("image_files", new JSONArray().put(img)).put("target", target);
                    else body.put("image_file", img);
                }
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
        }).start(), noCapture ? 0 : 450);
    }

    interface JobDone { void done(JSONObject r) throws Exception; }

    /** Result text as the same black stroked cards the attack plan uses; sections split at ALL-CAPS lines. */
    private void showLines(JSONObject r) {
        clearContent();
        List<String> notes = new ArrayList<>();
        JSONArray na = r.optJSONArray("notes");
        for (int i = 0; na != null && i < na.length(); i++) notes.add(na.optString(i));
        JSONArray lines = r.optJSONArray("lines");
        String head = "Result";
        List<String> cur = new ArrayList<>();
        for (int i = 0; lines != null && i < lines.length(); i++) {
            String ln = lines.optString(i);
            boolean heading = !ln.isEmpty() && ln.equals(ln.toUpperCase(Locale.US)) && ln.length() < 24
                    && !ln.startsWith(" ") && ln.matches("[A-Z ]+");
            if (heading) {
                addInfoCard(head, cur);
                head = ln.charAt(0) + ln.substring(1).toLowerCase(Locale.US);
                cur = new ArrayList<>();
            } else {
                cur.add(ln);
            }
        }
        addInfoCard(head, cur);
        addInfoCard("Notes", notes);
        logScroll.post(() -> logScroll.fullScroll(View.FOCUS_UP));
    }

    // START DEFENSE: step 1 circle the Builders button; NEXT reads the opened list and circles the best upgrade
    private JSONArray pickNames = new JSONArray();   // Build list screens captured so far (max 4)

    private void startDefense() {
        endGuide(null);
        guideMode = "upgrade";
        guideStep = 0;
        pickNames = new JSONArray();
        lastBestName = null;
        upgradeShown = false;
        JSONObject at = builderButton != null ? builderButton : defaultBuilderButton();
        showGuide(new JSONArray().put(mark(at.optDouble("u"), at.optDouble("v"), "1. Tap Build", "tap")));
        guideRow.setVisibility(View.VISIBLE);
        nextBtn.setVisibility(View.VISIBLE);
        nextBtn.setText("NEXT  ▸  capture screen 1 of " + SCAN_PAGES);
        backBtn.setText("USE SAVED");
        backBtn.setVisibility(View.VISIBLE);
        clearContent();
        List<String> howTo = new ArrayList<>();
        howTo.add("1. Tap the Build button (circled, bottom right) to open the list of possible upgrades.");
        howTo.add("2. Press NEXT to capture screen 1 of " + SCAN_PAGES + ". Scroll the list down one screen and press NEXT again, until all " + SCAN_PAGES + " are taken (or press DONE if the list is shorter).");
        howTo.add("3. The agents read the screens (and the free builders counter), check your base, loot and the war start time, then circle the best upgrade or say wait.");
        howTo.add("Already scouted your village? Press USE SAVED: no screenshots, advice from the saved village.");
        addInfoCard("Upgrade Suggestions", howTo);
        status.setTextColor(Color.rgb(245, 185, 66));
        status.setText("Tap the circled Build button, then NEXT.");
        tts.speak("Tap the build button, then press next.", TextToSpeech.QUEUE_FLUSH, null, "g1");
    }

    private void pickCapture() {
        if (busy) return;
        captureOnly(name -> {
            pickNames.put(name);
            int n = pickNames.length();
            tts.speak("Screen " + n + " of " + SCAN_PAGES, TextToSpeech.QUEUE_FLUSH, null, "scan" + n);
            if (n >= SCAN_PAGES) { submitPick(); return; }
            showGuide(new JSONArray());
            status.setTextColor(Color.rgb(245, 185, 66));
            status.setText("Screen " + n + " of " + SCAN_PAGES + " captured. Scroll the list down one screen, then press NEXT.");
            nextBtn.setText("NEXT  ▸  capture screen " + (n + 1) + " of " + SCAN_PAGES);
            backBtn.setText("DONE ▸ read now");
        });
    }

    private void submitPick() {
        JSONArray names = pickNames;
        runJobWith("/village/upgrade-pick", "Reading " + names.length() + " screen(s) of the Build list…", names, null,
                this::showUpgradeResult);
    }

    private JSONObject defaultBuilderButton() {
        try { return new JSONObject().put("u", 0.93).put("v", 0.88); } catch (Exception e) { return new JSONObject(); }
    }

    // The Build list scrolls and we may never touch the game, so the PLAYER scrolls: the overlay collapses to
    // the pill and takes read-only screenshots every ~2s, keeps every screen where the list moved, and when the
    // list stops moving (or the pill is tapped) the PC reads all screens together and ranks every upgrade.
    private static final int SCAN_PAGES = 4;   // Build list and Laboratory: 4 screens each
    private volatile boolean scanning = false, scanStop = false;
    private boolean upgradeShown = false;   // false: BACK button = "USE SAVED", true: "RESCAN"
    private String lastBestName = null;      // the recommended upgrade, when it still has to be found on screen

    interface ScanDone { void done(JSONArray names, String error); }

    private void startScan() { startScan(this::finishScan); }

    private void startScan(ScanDone cb) {
        if (busy || attacking || scanning) return;
        scanning = true;
        scanStop = false;
        lastBestName = null;
        saveFields();
        if (markers != null) markers.setVisibility(View.INVISIBLE);
        if (guides != null) guides.setVisibility(View.INVISIBLE);
        setPanelOpen(false, false);   // only the small pill stays; it must not cover the list
        tts.speak("Scanning. Scroll the list slowly, one screen at a time. I take " + SCAN_PAGES + " screens.",
                TextToSpeech.QUEUE_FLUSH, null, "scan0");
        String base = Api.base(this);
        new Thread(() -> {
            JSONArray names = new JSONArray();
            int pages = 0;
            long t0 = System.currentTimeMillis(), lastNew = t0;
            boolean first = true;
            String error = null;
            try {
                while (!scanStop && System.currentTimeMillis() - t0 < 120000) {
                    JSONObject r;
                    try {
                        r = Api.post(base + "/village/scan?max_pages=" + SCAN_PAGES + (first ? "&reset=true" : ""), null, 20000);
                    } catch (Exception e) {
                        if (first) throw e;
                        Thread.sleep(1500);
                        continue;
                    }
                    first = false;
                    if (r.optBoolean("new")) {
                        lastNew = System.currentTimeMillis();
                        names = r.optJSONArray("names");
                        if (r.optInt("pages") > pages) {
                            pages = r.optInt("pages");
                            int p = pages;
                            ui.post(() -> {
                                status.setText("Screen " + p + " of " + SCAN_PAGES + " captured. Scroll for the next one.");
                                tts.speak("Screen " + p + " of " + SCAN_PAGES, TextToSpeech.QUEUE_FLUSH, null, "scan" + p);
                            });
                        }
                        if (pages >= SCAN_PAGES) break;   // all 4 screens taken
                    } else if (pages >= 1 && System.currentTimeMillis() - lastNew > 12000) {
                        break;   // the list stopped moving: that was the end
                    }
                    Thread.sleep(2000);
                }
            } catch (Exception e) {
                error = e.getMessage();
            }
            JSONArray fin = names;
            String err = error;
            ui.post(() -> cb.done(fin, err));
        }).start();
    }

    /** Back from the scan: marks, guides and the panel return (the pill tap or the idle timeout ended it). */
    private void endScanUi() {
        scanning = false;
        if (guides != null && guidesOn()) guides.setVisibility(View.VISIBLE);
        if (markers != null) markers.setVisibility(View.VISIBLE);
        setPanelOpen(true, true);
    }

    private void finishScan(JSONArray names, String error) {
        endScanUi();
        if (error != null || names == null || names.length() == 0) {
            status.setTextColor(Color.rgb(239, 68, 68));
            status.setText("Scan failed: " + (error != null ? error : "no screen captured") + ". Open the Build list and press NEXT.");
            return;
        }
        runJobWith("/village/upgrade-pick", "Reading " + names.length() + " screen(s) of the Build list…", names, null,
                this::showUpgradeResult);
    }

    private void showUpgradeResult(JSONObject r) {
        showLines(r);
        JSONObject mk = r.optJSONObject("marker");
        String verdict = r.optString("verdict");
        pickNames = new JSONArray();
        lastBestName = (mk == null && !r.isNull("best_name")) ? r.optString("best_name", null) : null;
        if (mk != null) {
            showGuide(new JSONArray().put(mark(mk.optDouble("u"), mk.optDouble("v"), mk.optString("label"), "to")));
            status.setTextColor(Color.rgb(228, 228, 231));
            status.setText("Tap the circled upgrade, then Upgrade at the bottom and confirm.");
        } else if (lastBestName != null) {
            showGuide(new JSONArray());
            status.setTextColor(Color.rgb(245, 158, 11));
            status.setText("Best: " + lastBestName + ". Scroll the list to it, then press NEXT and it will be circled.");
        } else {
            showGuide(new JSONArray());
            status.setTextColor(Color.rgb(245, 158, 11));
            status.setText(r.optString("advice"));
        }
        upgradeShown = true;
        backBtn.setText("RESCAN");
        backBtn.setVisibility(View.VISIBLE);
        nextBtn.setText(lastBestName != null ? "NEXT  ▸  find it" : "NEXT  ▸  capture again");
        tts.speak(("upgrade".equals(verdict) ? "Upgrade " + (r.optJSONObject("best") != null ? r.optJSONObject("best").optString("name") : "")
                : r.optString("advice")), TextToSpeech.QUEUE_FLUSH, null, "g2");
    }

    /** After the recommendation: the player scrolled to the row, a fresh screenshot circles it. */
    private void locateBest() {
        String name = lastBestName;
        runJobWith("/village/upgrade-pick", "Looking for " + name + "…", null, name, r -> {
            JSONObject mk = r.optJSONObject("marker");
            if (mk != null) {
                showGuide(new JSONArray().put(mark(mk.optDouble("u"), mk.optDouble("v"), mk.optString("label"), "to")));
                status.setText("Tap the circled upgrade, then Upgrade at the bottom and confirm.");
                lastBestName = null;
                nextBtn.setText("NEXT  ▸  scan again");
            } else {
                status.setText(r.optString("advice", "Scroll until " + name + " is visible, then press NEXT."));
            }
        });
    }

    // SCOUT MY VILLAGE (Village Finder): a guided, read-only tour of your own village. The PC reads every screen
    // with AI vision (expensive), builds one snapshot (storages, builders and their timers, Laboratory, every
    // upgrade the game offers) and saves it in the backend database. Do it any time; a reminder comes every 2 days.
    // 9 screens in total, each taken when YOU press NEXT (so it is always exactly this many):
    //   step 0 = home village, steps 1-4 = Build list screens, steps 5-8 = Laboratory screens.
    private int selfStep = 0;
    private String selfHome;
    private JSONArray selfBuild = new JSONArray(), selfLab = new JSONArray();
    private static final int SELF_STEPS = 9;

    private void startSelfScout() {
        endGuide(null);
        guideMode = "self";
        selfStep = 0;
        selfHome = null;
        selfBuild = new JSONArray();
        selfLab = new JSONArray();
        showSelfStep();
    }

    private void showSelfStep() {
        String title, how;
        if (selfStep == 0) {
            title = "Screen 1 of 9: home village";
            how = "Open your HOME village, zoom fully out, keep the resource bar visible, then press NEXT.";
        } else if (selfStep <= 4) {
            int k = selfStep;
            title = "Screen " + (selfStep + 1) + " of 9: Build list " + k + " of 4";
            how = k == 1 ? "Tap Build (bottom right) so the list of upgrades opens (it also shows how many builders are free), then press NEXT."
                    : "Scroll the Build list down by one screen, then press NEXT.";
        } else {
            int k = selfStep - 4;
            title = "Screen " + (selfStep + 1) + " of 9: Laboratory " + k + " of 4";
            how = k == 1 ? "Close the Build list. Tap your Laboratory > Research so the troop list opens, then press NEXT."
                    : "Scroll the Laboratory list down by one screen, then press NEXT.";
        }
        clearContent();
        List<String> l = new ArrayList<>();
        l.add(how);
        if (selfStep >= 1 && selfStep != 5) l.add("Short list? Press the left button to skip the rest of this list.");
        addInfoCard(title, l);
        showGuide(new JSONArray());
        guideRow.setVisibility(View.VISIBLE);
        nextBtn.setVisibility(View.VISIBLE);
        nextBtn.setText("NEXT  ▸  capture");
        backBtn.setText(selfStep >= 5 ? "DONE ▸ read" : "NEXT LIST ▸");
        backBtn.setVisibility(selfStep == 0 || selfStep == 1 || selfStep == 5 ? View.GONE : View.VISIBLE);
        status.setTextColor(Color.rgb(245, 185, 66));
        status.setText(title + ". Nine screens in all, read with AI at the end (about a minute).");
        tts.speak(title, TextToSpeech.QUEUE_FLUSH, null, "self" + selfStep);
    }

    private void selfNext() {
        if (busy) return;
        captureOnly(name -> {
            if (selfStep == 0) selfHome = name;
            else if (selfStep <= 4) selfBuild.put(name);
            else selfLab.put(name);
            selfStep++;
            if (selfStep >= SELF_STEPS) submitSelfScout(); else showSelfStep();
        });
    }

    /** Short list: leave out the rest of this list (Build list -> Laboratory, Laboratory -> read everything). */
    private void selfSkip() {
        if (busy) return;
        if (selfStep >= 1 && selfStep <= 4) { selfStep = 5; showSelfStep(); }
        else submitSelfScout();
    }

    private void submitSelfScout() {
        if (selfHome == null && selfBuild.length() == 0 && selfLab.length() == 0) {
            endGuide("Nothing was captured: start again and press NEXT on each step.");
            return;
        }
        try {
            JSONObject body = new JSONObject();
            if (selfHome != null) body.put("home_file", selfHome);
            body.put("build_files", selfBuild).put("lab_files", selfLab);
            guideRow.setVisibility(View.GONE);
            int n = (selfHome != null ? 1 : 0) + selfBuild.length() + selfLab.length();
            runJobBody("/village/self-scout", "Reading " + n + " screens of your village (this takes a minute)…", null, null,
                    body, r -> {
                        guideMode = "";
                        showLines(r);
                        status.setTextColor(Color.rgb(228, 228, 231));
                        status.setText("Village scouted and saved. I'll remind you to scout again in 2 days.");
                        tts.speak(r.optString("speech", "Village scouted and saved."), TextToSpeech.QUEUE_FLUSH, null, "selfdone");
                    });
        } catch (Exception e) {
            status.setText("Could not start the scout: " + e.getMessage());
        }
    }

    /** One read-only screenshot (overlay hidden for it): hands back the saved file name. */
    private void captureOnly(java.util.function.Consumer<String> then) {
        if (busy) return;
        busy = true;
        status.setText("Hiding overlay and capturing…");
        hideForCapture();
        String base = Api.base(this);
        ui.postDelayed(() -> new Thread(() -> {
            try {
                JSONObject cap;
                try {
                    cap = Api.post(base + "/capture", null, 30000);
                } finally {
                    ui.post(this::applyAlpha);
                }
                String name = cap.getString("name");
                ui.post(() -> { busy = false; then.accept(name); });
            } catch (Exception e) {
                ui.post(() -> {
                    busy = false;
                    status.setTextColor(Color.rgb(239, 68, 68));
                    status.setText("Capture failed: " + e.getMessage());
                });
            }
        }).start(), 450);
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
            markerLp.alpha = 1f;   // the ghost's own opacity follows the ◐ button (MarkerView.ghostAlpha)
            try { wm.updateViewLayout(markers, markerLp); } catch (Exception ignored) {}
            guideRow.setVisibility(View.VISIBLE);
            backBtn.setVisibility(View.GONE);
            nextBtn.setVisibility(View.VISIBLE);
            nextBtn.setText("REALIGN");
            status.setTextColor(Color.rgb(228, 228, 231));
            status.setText("Ghost base shown on the yellow corner marks. Drag each real building (from the tray or the village) onto its ghost: "
                    + "red defense, purple army, yellow resource, cyan walls. Not lined up? Move the grid corners into the yellow marks and press REALIGN.");
            tts.speak("Ghost base ready. Drag your buildings under it.", TextToSpeech.QUEUE_FLUSH, null, "lay");
        });
    }

    private void guideNext() {
        if ("self".equals(guideMode)) { selfNext(); return; }
        if ("upgrade".equals(guideMode)) { if (lastBestName != null) locateBest(); else if (upgradeShown) startDefense(); else pickCapture(); }
        else if ("layout".equals(guideMode)) layoutOverlay();
    }

    private void guideBack() {
        if ("self".equals(guideMode)) selfSkip();
        else if ("upgrade".equals(guideMode)) {
            if (upgradeShown) startDefense();                       // RESCAN
            else if (pickNames.length() > 0) submitPick();          // DONE: read the screens taken so far
            else savedAdvice();                                     // USE SAVED
        }
    }

    /** No screenshots at all: advice from the saved village (Village Finder): war, loot, builders, lab. */
    private void savedAdvice() {
        runJobBody("/village/advice", "Planning from your saved village…", null, null, new JSONObject(), r -> {
            showLines(r);
            status.setTextColor(Color.rgb(228, 228, 231));
            status.setText("Advice from your saved village. Capture the Build list for fresh costs.");
            upgradeShown = true;
            backBtn.setText("RESCAN");
            tts.speak(r.optString("speech", ""), TextToSpeech.QUEUE_FLUSH, null, "adv");
        });
    }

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
        // keep both the sidebar panel and the bottom-left pill above the markers
        wm.removeView(panel);
        wm.removeView(bubble);
        wm.addView(panel, panelLp);
        wm.addView(bubble, bubbleLp);
    }

    /** ◎: show/hide only the building overlay. The panel's pill minimizes only the panel, so you can
     *  see the buildings without the box, or the screen without the buildings. */
    private void toggleBuildingOverlay() {
        if (markers == null) { status.setText("No building overlay yet: run Layout Overlay or Upgrade Suggestions."); return; }
        boolean show = markers.getVisibility() != View.VISIBLE;
        markers.setVisibility(show ? View.VISIBLE : View.INVISIBLE);
        status.setText(show ? "Building overlay shown." : "Building overlay hidden. Press ◎ to show it again.");
    }

    // ---------- attack mode ----------

    /** START ATTACK: capture + plan straight away. */
    private void startAttack() {
        if (busy) return;
        captureAndPlan();  // drop spots come from the red line on the attack screenshot: nothing to fit
    }

    private void showFit(Runnable then) {
        float[] start = corners != null ? corners : CornerView.decode(Api.prefs(this).getString("corners", ""));
        fit = new CornerView(this, start != null ? start : CornerView.defaults());
        afterFit = then;
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        wm.addView(fit, lp);
        if (!expanded) setPanelOpen(true, false);
        // keep both the sidebar panel and always-visible pill above the corner diamond
        wm.removeView(panel);
        wm.removeView(bubble);
        wm.addView(panel, panelLp);
        wm.addView(bubble, bubbleLp);
        attackBtn.setText("LOCK CORNERS");
        status.setTextColor(Color.WHITE);
        status.setText("Zoom fully out, align the 4 corners onto the grass, then tap LOCK CORNERS.");
    }

    private void lockFit() {
        corners = fit.corners();
        Api.prefs(this).edit().putString("corners", CornerView.encode(corners)).apply();
        try { wm.removeView(fit); } catch (Exception ignored) {}
        fit = null;
        if (guides != null) guides.setCorners(corners);
        else if (guidesOn()) showGuides(true);
        attackBtn.setText(attacking ? "STOP ATTACK" : "START ATTACK");
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setText("Corners saved: the yellow marks, the ghost base and the attack now use them.");
        Runnable next = afterFit;
        afterFit = null;
        if (next != null) next.run();
    }

    /** After a re-fit during the attack: move every marker to the new corners (no new scan needed). */
    private void applyCorners() {
        if (markers == null) return;
        if (cornerGrid) {
            markers.setCorners(corners);
            line("Markers moved to the new corners.");
        } else {
            line("Start a new attack to remap positions from the scout screenshot.");
        }
    }

    private void captureAndPlan() {
        if (busy) return;
        busy = true;
        attackBtn.setEnabled(false);
        attackBtn.setText("READING YOUR ARMY…");
        clearContent();
        status.setText("Hiding overlay and reading your troop bar…");
        hideForCapture();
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
                    attackBtn.setText("START ATTACK");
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
        scoutBtn.setVisibility(View.GONE);
        rescoutBtn.setVisibility(View.VISIBLE);
        attackSteps = r.optJSONArray("steps");
        if (attackSteps == null) attackSteps = new JSONArray();
        attackBtn.setEnabled(true);
        attackBtn.setText("STOP ATTACK");
        status.setTextColor(Color.rgb(228, 228, 231));
        status.setText("Deploy your first unit: timer starts on your first touch.");
        clearContent();

        String matchMeta = r.optString("mode");
        if (r.has("match")) matchMeta = matchMeta + " " + Api.pct(r.optDouble("match", 0));
        addPlanHeader(r.optString("scenario"), r.optString("entry_side"), matchMeta);
        if (r.optDouble("p1", 0) > 0 || r.optDouble("p2", 0) > 0 || r.optDouble("p3", 0) > 0) {
            addStarRow(r.optDouble("p1"), r.optDouble("p2"), r.optDouble("p3"));
        }

        JSONObject unitsFormatted = r.optJSONObject("units");
        JSONObject brought = r.optJSONObject("brought");
        renderUnitSections(
                unitsFormatted,
                brought != null ? brought.optJSONObject("troops") : null,
                brought != null ? brought.optJSONObject("spells") : null,
                brought != null ? brought.optJSONArray("heroes") : null,
                brought != null && !brought.isNull("siege") ? brought.optString("siege") : null
        );

        if (attackSteps.length() > 0) {
            addSectionLabel("Attack Plan");
            for (int i = 0; i < attackSteps.length(); i++) {
                JSONObject s = attackSteps.optJSONObject(i);
                addStepRow(s.optInt("t"), s.optString("kind"), s.optString("unit"),
                        s.optInt("count", 1), s.optString("note"), s.optString("image_url", null));
            }
        }

        // Bottom section: all attack prediction notes & mapping metadata from the backend
        List<String> details = new ArrayList<>();
        JSONArray notes = r.optJSONArray("notes");
        for (int i = 0; notes != null && i < notes.length(); i++) {
            details.add(notes.optString(i));
        }
        if (!r.optBoolean("screen_mapped")) {
            details.add("No screen coordinates (JSON layout) — follow the timed text steps.");
        } else if (r.optBoolean("corner_grid")) {
            details.add("Screen markers mapped using your fitted village corners.");
        }
        if (r.optInt("attack_id", 0) > 0) {
            details.add("Attack #" + r.optInt("attack_id") + " · Run #" + r.optInt("run_id"));
        }
        addInfoCard("Model Details", details);

        if (!guideMode.isEmpty()) endGuide(null);
        if (markers == null) {
            markers = new MarkerView(this);
            markerLp = new WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT,
                    WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                            | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                    PixelFormat.TRANSLUCENT);
            markerLp.gravity = Gravity.TOP | Gravity.START;
            markerLp.alpha = Math.max(0.7f, Api.prefs(this).getInt("alpha", 70) / 100f);
            wm.addView(markers, markerLp);
            // keep both the sidebar panel and the bottom-left pill above the markers
            wm.removeView(panel);
            wm.removeView(bubble);
            wm.addView(panel, panelLp);
            wm.addView(bubble, bubbleLp);
        }
        cornerGrid = r.optBoolean("corner_grid");
        // always the backend's u/v: they are snapped just outside the red line seen on the attack screenshot
        // (re-mapping tiles through the corners here would undo that and put drops back on the red area)
        markers.setCorners(null);
        planAt = android.os.SystemClock.uptimeMillis();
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
        long nowMs = android.os.SystemClock.uptimeMillis();
        if (nowMs - planAt > MAX_ATTACK_MS) { stopAttack("✔ Battle time is over."); return; }  // never leave markers behind
        if (attackStart < 0 && nowMs - planAt > AUTO_START_MS) startTimer("no drop seen: started automatically");
        float el = attackStart < 0 ? -1 : (nowMs - attackStart) / 1000f;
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
        attackBtn.setText("START ATTACK");
        status.setText(msg);
        status.setTextColor(Color.rgb(228, 228, 231));
        setPanelOpen(false, true);  // battle over: markers gone, panel tucked away, only the pill stays
        tts.speak(msg.replace("✔", ""), TextToSpeech.QUEUE_FLUSH, null, "end");
    }
}
