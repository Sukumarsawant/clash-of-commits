package com.clashofcommits.warroom;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.os.Handler;
import android.view.View;
import android.widget.ImageView;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** ClashKing asset URL mapping, noisy unit parser/splitter, async WebP loader, and yellow vector stars. */
final class ClashAssets {
    private static final Map<String, Bitmap> CACHE = new ConcurrentHashMap<>();
    private static final Map<String, Boolean> FAILED = new ConcurrentHashMap<>();
    private static final ExecutorService POOL = Executors.newFixedThreadPool(4);

    private static final Map<String, String> SPELL_ALIASES = new HashMap<>();
    private static final Map<String, String> TROOP_ALIASES = new HashMap<>();
    private static final Map<String, String> HERO_ALIASES = new HashMap<>();
    private static final Map<String, String> SIEGE_ALIASES = new HashMap<>();

    static {
        SPELL_ALIASES.put("rage", "rage_spell");
        SPELL_ALIASES.put("heal", "healing_spell");
        SPELL_ALIASES.put("healing", "healing_spell");
        SPELL_ALIASES.put("freeze", "freeze_spell");
        SPELL_ALIASES.put("poison", "poison_spell");
        SPELL_ALIASES.put("lightning", "lightning_spell");
        SPELL_ALIASES.put("zap", "lightning_spell");
        SPELL_ALIASES.put("earthquake", "earthquake_spell");
        SPELL_ALIASES.put("quake", "earthquake_spell");
        SPELL_ALIASES.put("jump", "jump_spell");
        SPELL_ALIASES.put("invisibility", "invisibility_spell");
        SPELL_ALIASES.put("invis", "invisibility_spell");
        SPELL_ALIASES.put("haste", "haste_spell");
        SPELL_ALIASES.put("clone", "clone_spell");
        SPELL_ALIASES.put("recall", "recall_spell");
        SPELL_ALIASES.put("skeleton", "skeleton_spell");
        SPELL_ALIASES.put("bat", "bat_spell");
        SPELL_ALIASES.put("overgrowth", "overgrowth_spell");

        TROOP_ALIASES.put("hog", "hog_rider");
        TROOP_ALIASES.put("hogs", "hog_rider");
        TROOP_ALIASES.put("hog_riders", "hog_rider");
        TROOP_ALIASES.put("healers", "healer");
        TROOP_ALIASES.put("miners", "miner");
        TROOP_ALIASES.put("wizards", "wizard");
        TROOP_ALIASES.put("wall_breakers", "wall_breaker");
        TROOP_ALIASES.put("wb", "wall_breaker");
        TROOP_ALIASES.put("super_wb", "super_wall_breaker");
        TROOP_ALIASES.put("swb", "super_wall_breaker");
        TROOP_ALIASES.put("baby_drag", "baby_dragon");
        TROOP_ALIASES.put("bdrag", "baby_dragon");
        TROOP_ALIASES.put("edrag", "electro_dragon");
        TROOP_ALIASES.put("coco_loon", "balloon");
        TROOP_ALIASES.put("loon", "balloon");
        TROOP_ALIASES.put("balloons", "balloon");
        TROOP_ALIASES.put("sneaky_gob", "sneaky_goblin");
        TROOP_ALIASES.put("sgob", "sneaky_goblin");
        TROOP_ALIASES.put("golems", "golem");
        TROOP_ALIASES.put("witches", "witch");
        TROOP_ALIASES.put("valkyries", "valkyrie");
        TROOP_ALIASES.put("dragons", "dragon");
        TROOP_ALIASES.put("electro_dragons", "electro_dragon");
        TROOP_ALIASES.put("yetis", "yeti");
        TROOP_ALIASES.put("bowlers", "bowler");
        TROOP_ALIASES.put("minions", "minion");
        TROOP_ALIASES.put("giants", "giant");
        TROOP_ALIASES.put("archers", "archer");
        TROOP_ALIASES.put("barbarians", "barbarian");
        TROOP_ALIASES.put("goblins", "goblin");
        TROOP_ALIASES.put("lava_hounds", "lava_hound");
        TROOP_ALIASES.put("root_riders", "root_rider");
        TROOP_ALIASES.put("pekka", "pekka");

        HERO_ALIASES.put("queen", "archer_queen");
        HERO_ALIASES.put("aq", "archer_queen");
        HERO_ALIASES.put("king", "barbarian_king");
        HERO_ALIASES.put("bk", "barbarian_king");
        HERO_ALIASES.put("warden", "grand_warden");
        HERO_ALIASES.put("gw", "grand_warden");
        HERO_ALIASES.put("rc", "royal_champion");
        HERO_ALIASES.put("champ", "royal_champion");
        HERO_ALIASES.put("mp", "minion_prince");

        SIEGE_ALIASES.put("sb", "siege_barracks");
        SIEGE_ALIASES.put("ll", "log_launcher");
        SIEGE_ALIASES.put("log", "log_launcher");
    }

    static final class ParsedUnit {
        final String name;
        final String countLabel;
        final String kind;

        ParsedUnit(String name, String countLabel, String kind) {
            this.name = name;
            this.countLabel = countLabel;
            this.kind = kind;
        }
    }

    private ClashAssets() {}

    static String stripNoise(String raw) {
        if (raw == null) return "";
        String s = raw.replaceAll("(?i)\\((?:lvl|level|lv)\\s*\\d+\\)", "");
        s = s.replaceAll("(?i)\\b(?:lvl|level|lv)\\.?\\s*\\d+\\b", "");
        s = s.replaceAll("(?i)^[x×]?\\s*\\d+\\s*[x×*]?\\s+", "");
        s = s.replaceAll("(?i)\\s+[x×*]\\d+$", "");
        return s.replaceAll("\\s+", " ").trim();
    }

    static String cleanName(String name) {
        String s = stripNoise(name).toLowerCase(Locale.US)
                .replace("-", "_")
                .replace(" ", "_")
                .replace(".", "")
                .replace("?", "")
                .replace("\\q", "")
                .replace("\u2019", "")
                .replace("'", "")
                .replaceAll("_+", "_")
                .replaceAll("^_+|_+$", "");
        return s;
    }

    static String inferKind(String rawName, String fallbackKind) {
        String slug = cleanName(rawName);
        if (HERO_ALIASES.containsKey(slug) || HERO_ALIASES.containsValue(slug)
                || slug.contains("queen") || slug.contains("king")
                || slug.contains("warden") || slug.contains("champion") || "minion_prince".equals(slug)) {
            return "hero";
        }
        if (SIEGE_ALIASES.containsKey(slug) || SIEGE_ALIASES.containsValue(slug)
                || slug.contains("barracks") || slug.contains("launcher")
                || slug.contains("wrecker") || slug.contains("blimp")
                || slug.contains("slammer") || slug.contains("flinger") || slug.contains("drill")) {
            return "siege";
        }
        if (SPELL_ALIASES.containsKey(slug) || slug.endsWith("_spell")) {
            return "spell";
        }
        return fallbackKind != null ? fallbackKind : "troop";
    }

    static String urlFor(String name, String kind) {
        String slug = cleanName(name);
        String resolvedKind = kind != null ? kind : inferKind(name, "troop");
        if ("spell".equals(resolvedKind)) {
            String spellSlug = SPELL_ALIASES.get(slug);
            if (spellSlug == null) spellSlug = slug.endsWith("_spell") ? slug : slug + "_spell";
            return "https://assets.clashk.ing/spells/" + spellSlug + ".webp";
        }
        if ("hero".equals(resolvedKind)) {
            String heroSlug = HERO_ALIASES.getOrDefault(slug, slug);
            return "https://assets.clashk.ing/heroes/" + heroSlug + "/icon.webp";
        }
        if ("siege".equals(resolvedKind)) {
            String siegeSlug = SIEGE_ALIASES.getOrDefault(slug, slug);
            return "https://assets.clashk.ing/troops/" + siegeSlug + "/icon.webp";
        }
        String troopSlug = TROOP_ALIASES.get(slug);
        if (troopSlug == null) {
            if (slug.endsWith("_ies")) troopSlug = slug.substring(0, slug.length() - 3) + "y";
            else if (slug.endsWith("s") && !slug.endsWith("ss") && TROOP_ALIASES.containsValue(slug.substring(0, slug.length() - 1))) {
                troopSlug = slug.substring(0, slug.length() - 1);
            } else {
                troopSlug = slug;
            }
        }
        return "https://assets.clashk.ing/troops/" + troopSlug + "/icon.webp";
    }

    /** Split noisy strings like "38x Hog Rider, 9x Wizard" or "Rage / Heal" into clean unit items. */
    static List<ParsedUnit> splitUnitText(String raw, String fallbackKind, String defaultLabel) {
        List<ParsedUnit> out = new ArrayList<>();
        if (raw == null || raw.trim().isEmpty()) return out;
        String[] parts = raw.split("[,+/;|\\n]+");
        Pattern lead = Pattern.compile("^(\\d+)\\s*[x×*]?\\s+(.+)$", Pattern.CASE_INSENSITIVE);
        Pattern leadX = Pattern.compile("^[x×]\\s*(\\d+)\\s+(.+)$", Pattern.CASE_INSENSITIVE);
        for (String p : parts) {
            String part = p.trim();
            if (part.isEmpty()) continue;
            String label = defaultLabel;
            String namePart = part;
            Matcher m1 = lead.matcher(part);
            Matcher m2 = leadX.matcher(part);
            if (m1.matches()) {
                label = "x" + m1.group(1);
                namePart = m1.group(2).trim();
            } else if (m2.matches()) {
                label = "x" + m2.group(1);
                namePart = m2.group(2).trim();
            }
            String clean = stripNoise(namePart);
            if (!clean.isEmpty()) {
                out.add(new ParsedUnit(clean, label, inferKind(clean, fallbackKind)));
            }
        }
        return out;
    }

    static void loadInto(ImageView view, String name, String kind, Handler ui) {
        loadUrl(view, urlFor(name, kind), ui);
    }

    /** Bitmap if already downloaded, else null and a background download; `onReady` runs on the UI thread after it. */
    static Bitmap peekOrLoad(String url, Handler ui, Runnable onReady) {
        if (url == null || url.isEmpty()) return null;
        Bitmap cached = CACHE.get(url);
        if (cached != null || Boolean.TRUE.equals(FAILED.get(url)) || !LOADING.add(url)) return cached;
        POOL.execute(() -> {
            Bitmap bmp = null;
            HttpURLConnection con = null;
            try {
                con = (HttpURLConnection) new URL(url).openConnection();
                con.setConnectTimeout(5000);
                con.setReadTimeout(7000);
                if (con.getResponseCode() == 200) {
                    try (InputStream in = con.getInputStream()) {
                        bmp = BitmapFactory.decodeStream(in);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (con != null) con.disconnect();
            }
            if (bmp == null) FAILED.put(url, Boolean.TRUE); else CACHE.put(url, bmp);
            LOADING.remove(url);
            ui.post(onReady);
        });
        return null;
    }

    private static final java.util.Set<String> LOADING = ConcurrentHashMap.newKeySet();

    static void loadUrl(ImageView view, String url, Handler ui) {
        if (url == null || url.isEmpty()) {
            view.setImageDrawable(null);
            return;
        }
        view.setTag(url);
        Bitmap cached = CACHE.get(url);
        if (cached != null) {
            view.setImageBitmap(cached);
            return;
        }
        view.setImageDrawable(null);
        if (Boolean.TRUE.equals(FAILED.get(url))) return;

        POOL.execute(() -> {
            Bitmap bmp = null;
            HttpURLConnection con = null;
            try {
                con = (HttpURLConnection) new URL(url).openConnection();
                con.setConnectTimeout(5000);
                con.setReadTimeout(7000);
                if (con.getResponseCode() == 200) {
                    try (InputStream in = con.getInputStream()) {
                        bmp = BitmapFactory.decodeStream(in);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (con != null) con.disconnect();
            }
            if (bmp == null) {
                FAILED.put(url, Boolean.TRUE);
                return;
            }
            CACHE.put(url, bmp);
            Bitmap ready = bmp;
            ui.post(() -> {
                if (url.equals(view.getTag())) view.setImageBitmap(ready);
            });
        });
    }

    /** Crisp 5-point yellow vector stars (no emoji dependency). */
    static final class StarRowView extends View {
        private final int count;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path path = new Path();

        StarRowView(Context c, int count) {
            super(c);
            this.count = count;
            paint.setColor(Color.rgb(250, 204, 21));
            paint.setStyle(Paint.Style.FILL);
        }

        @Override
        protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
            float d = getResources().getDisplayMetrics().density;
            int size = Math.round(11 * d);
            int gap = Math.round(2 * d);
            int w = count * size + Math.max(0, count - 1) * gap;
            setMeasuredDimension(w, size);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            float d = getResources().getDisplayMetrics().density;
            float size = 11f * d;
            float gap = 2f * d;
            float rOuter = size * 0.48f;
            float rInner = rOuter * 0.42f;
            float cy = getHeight() / 2f;
            for (int i = 0; i < count; i++) {
                float cx = i * (size + gap) + size / 2f;
                drawStar(canvas, cx, cy, rOuter, rInner);
            }
        }

        private void drawStar(Canvas canvas, float cx, float cy, float ro, float ri) {
            path.reset();
            for (int i = 0; i < 10; i++) {
                double angle = -Math.PI / 2.0 + i * Math.PI / 5.0;
                float r = (i % 2 == 0) ? ro : ri;
                float x = cx + (float) (Math.cos(angle) * r);
                float y = cy + (float) (Math.sin(angle) * r);
                if (i == 0) path.moveTo(x, y);
                else path.lineTo(x, y);
            }
            path.close();
            canvas.drawPath(path, paint);
        }
    }
}
