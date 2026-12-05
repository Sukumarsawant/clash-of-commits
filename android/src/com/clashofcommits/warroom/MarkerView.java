package com.clashofcommits.warroom;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Full-screen, touch-through layer that draws where to deploy: a ring + label per step.
 * Defense mode instead outlines where every building of your village should go (colour = category).
 * Current steps are bright and pulse; the next ones within 10s are dim with a countdown; done ones vanish.
 */
public class MarkerView extends View {
    private JSONArray steps = new JSONArray();
    private float elapsed = -1;   // seconds since the first drop; -1 = timer not started yet
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textBg = new Paint(Paint.ANTI_ALIAS_FLAG);
    static final float NOW_WINDOW = 6f, AHEAD = 10f;

    public MarkerView(Context c) {
        super(c);
        ring.setStyle(Paint.Style.STROKE);
        text.setColor(Color.WHITE);
        text.setTypeface(Typeface.DEFAULT_BOLD);
        textBg.setColor(Color.argb(170, 0, 0, 0));
    }

    void setSteps(JSONArray s) { steps = s; placement = null; guide = null; invalidate(); }

    // ---------- defense mode: where each building should go ----------
    private JSONArray placement;    // [{type, label, category, ring, u, v, poly: [[u,v] x4]}]

    static final int WALL = Color.rgb(0, 229, 255);   // bright cyan: not used by any other category
    private boolean ghost = false;   // low-opacity "ghost base" to build under

    void setGhost(boolean g) { ghost = g; invalidate(); }

    void setPlacement(JSONArray p) { placement = p; guide = null; ghost = false; invalidate(); }

    // ---------- guide mode: pulsing circles / arrows telling the player where to tap or drag ----------
    // marks: [{u, v, label, color: "tap"|"from"|"to", from_u?, from_v?, poly?: [[u,v] x4]}]
    private JSONArray guide;

    void setGuide(JSONArray g) { guide = g; placement = null; invalidate(); }

    private void drawGuide(Canvas c, float w, float h, float dp) {
        float pulse = (float) (0.5 + 0.5 * Math.sin(System.currentTimeMillis() / 180.0));
        for (int i = 0; i < guide.length(); i++) {
            JSONObject m = guide.optJSONObject(i);
            if (m == null) continue;
            String kind = m.optString("color", "tap");
            int col = "from".equals(kind) ? Color.rgb(239, 68, 68) : "to".equals(kind) ? Color.rgb(34, 197, 94)
                    : Color.rgb(245, 158, 11);
            float x = (float) m.optDouble("u") * w, y = (float) m.optDouble("v") * h;
            JSONArray polys = m.optJSONArray("polys");  // many tiles at once (walls)
            for (int q = 0; polys != null && q < polys.length(); q++) {
                JSONArray pq = polys.optJSONArray(q);
                android.graphics.Path wp = new android.graphics.Path();
                for (int k = 0; k < 4; k++) {
                    JSONArray pt = pq.optJSONArray(k);
                    float px = (float) pt.optDouble(0) * w, py = (float) pt.optDouble(1) * h;
                    if (k == 0) wp.moveTo(px, py); else wp.lineTo(px, py);
                }
                wp.close();
                fill.setColor(WALL); fill.setAlpha(220);
                c.drawPath(wp, fill);
            }
            JSONArray poly = m.optJSONArray("poly");
            if (poly != null && poly.length() == 4) {
                android.graphics.Path path = new android.graphics.Path();
                for (int k = 0; k < 4; k++) {
                    JSONArray pt = poly.optJSONArray(k);
                    float px = (float) pt.optDouble(0) * w, py = (float) pt.optDouble(1) * h;
                    if (k == 0) path.moveTo(px, py); else path.lineTo(px, py);
                }
                path.close();
                fill.setColor(col); fill.setAlpha(90);
                c.drawPath(path, fill);
            }
            if (m.has("from_u")) {  // arrow from -> here
                float fx = (float) m.optDouble("from_u") * w, fy = (float) m.optDouble("from_v") * h;
                ring.setColor(Color.WHITE); ring.setAlpha(230); ring.setStrokeWidth(3 * dp);
                c.drawLine(fx, fy, x, y, ring);
                double a = Math.atan2(y - fy, x - fx), L = 14 * dp;
                c.drawLine(x, y, (float) (x - L * Math.cos(a - 0.45)), (float) (y - L * Math.sin(a - 0.45)), ring);
                c.drawLine(x, y, (float) (x - L * Math.cos(a + 0.45)), (float) (y - L * Math.sin(a + 0.45)), ring);
            }
            float r = (22 + 8 * pulse) * dp;
            ring.setColor(col); ring.setAlpha(255); ring.setStrokeWidth(4 * dp);
            fill.setColor(col); fill.setAlpha(60);
            c.drawCircle(x, y, r, fill);
            c.drawCircle(x, y, r, ring);
            String label = m.optString("label");
            if (!label.isEmpty()) {
                text.setTextSize(14 * dp);
                float tw = text.measureText(label);
                float ly = y - r - 8 * dp;
                c.drawRoundRect(x - tw / 2 - 6 * dp, ly - 16 * dp, x + tw / 2 + 6 * dp, ly + 5 * dp, 6 * dp, 6 * dp, textBg);
                text.setColor(Color.WHITE);
                c.drawText(label, x - tw / 2, ly, text);
            }
        }
        postInvalidateDelayed(50);  // keep pulsing
    }

    static int categoryColor(String cat, String type) {
        if ("TownHall".equals(type)) return Color.WHITE;
        if ("ClanCastle".equals(type)) return Color.rgb(34, 197, 94);
        switch (cat) {
            case "defense": return Color.rgb(239, 68, 68);
            case "army": return Color.rgb(168, 85, 247);
            case "resource": return Color.rgb(250, 204, 21);
            default: return Color.rgb(148, 163, 184);
        }
    }

    /** Sprite opacity follows the panel's opacity button (◐): 30%..100% setting -> 20%..65% art. */
    private int ghostAlpha() {
        int a = Api.prefs(getContext()).getInt("alpha", 70);
        return Math.round(255 * 0.65f * Math.max(0.3f, Math.min(1f, a / 100f)));
    }

    private final Paint sprite = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    private final android.os.Handler ui = new android.os.Handler(android.os.Looper.getMainLooper());
    private final android.graphics.RectF dst = new android.graphics.RectF();

    /** Level-1 building art standing on its footprint at ~45% opacity. False (-> plain block) until the image
     *  has downloaded, or when there is none for this type. */
    /** Art for types an older backend sent no URL for: walls and the Builder Hut. */
    private static String fallbackUrl(String type) {
        String base = "https://assets.clashk.ing/buildings/home-village/";
        if ("Wall".equals(type)) return base + "wall/level_1.webp";
        if ("BuilderHut".equals(type)) return base + "builder%27s_hut/level_1.webp";
        return "";
    }

    private boolean drawSprite(Canvas c, JSONObject b, float[] xs, float[] ys) {
        String url = b.optString("image", "");
        if (url.isEmpty()) url = fallbackUrl(b.optString("type"));
        if (url.isEmpty()) return false;
        android.graphics.Bitmap bmp = ClashAssets.peekOrLoad(url, ui, this::invalidate);
        if (bmp == null) return false;
        float left = Math.min(Math.min(xs[0], xs[1]), Math.min(xs[2], xs[3]));
        float right = Math.max(Math.max(xs[0], xs[1]), Math.max(xs[2], xs[3]));
        float cx = (left + right) / 2, bottom = ys[2] - (ys[2] - ys[0]) * 0.12f;
        float w = (right - left) * 1.12f, h = w * bmp.getHeight() / bmp.getWidth();
        dst.set(cx - w / 2, bottom - h, cx + w / 2, bottom);
        sprite.setAlpha(ghostAlpha());
        c.drawBitmap(bmp, null, dst, sprite);
        return true;
    }

    /** Every building drawn as a little block where it should stand (base diamond + raised roof + name),
     *  walls as grey tiles, so the player can put each real building on top of its ghost. */
    private void drawPlacement(Canvas c, float w, float h, float dp) {
        android.graphics.Path base = new android.graphics.Path(), roof = new android.graphics.Path();
        for (int pass = 0; pass < 2; pass++) {      // walls first, buildings on top
            for (int i = 0; i < placement.length(); i++) {
                JSONObject b = placement.optJSONObject(i);
                JSONArray poly = b == null ? null : b.optJSONArray("poly");
                if (poly == null || poly.length() < 4) continue;
                boolean wall = "wall".equals(b.optString("category"));
                if (wall != (pass == 0)) continue;
                float[] xs = new float[4], ys = new float[4];
                for (int k = 0; k < 4; k++) {
                    JSONArray pt = poly.optJSONArray(k);
                    xs[k] = (float) pt.optDouble(0) * w;
                    ys[k] = (float) pt.optDouble(1) * h;
                }
                base.reset();
                base.moveTo(xs[0], ys[0]);
                for (int k = 1; k < 4; k++) base.lineTo(xs[k], ys[k]);
                base.close();
                if (wall) {
                    if (ghost && drawSprite(c, b, xs, ys)) continue;
                    fill.setColor(WALL); fill.setAlpha(ghost ? 150 : 200);
                    c.drawPath(base, fill);
                    ring.setColor(WALL); ring.setAlpha(255); ring.setStrokeWidth(1.2f * dp);
                    c.drawPath(base, ring);
                    continue;
                }
                if (ghost && drawSprite(c, b, xs, ys)) continue;   // real building art, low opacity
                int col = categoryColor(b.optString("category"), b.optString("type"));
                fill.setColor(col); fill.setAlpha(ghost ? 45 : 70);
                c.drawPath(base, fill);
                ring.setColor(col); ring.setAlpha(ghost ? 150 : 255); ring.setStrokeWidth(1.5f * dp);
                c.drawPath(base, ring);
                // raised roof: the footprint shrunk to 70% and lifted, like a building standing there
                float cx = (xs[0] + xs[2]) / 2, cy = (ys[0] + ys[2]) / 2;
                float lift = (ys[2] - ys[0]) * 0.45f;
                roof.reset();
                for (int k = 0; k < 4; k++) {
                    float rx = cx + (xs[k] - cx) * 0.7f, ry = cy + (ys[k] - cy) * 0.7f - lift;
                    if (k == 0) roof.moveTo(rx, ry); else roof.lineTo(rx, ry);
                    c.drawLine(cx + (xs[k] - cx) * 0.7f, cy + (ys[k] - cy) * 0.7f, rx, ry, ring);
                }
                roof.close();
                fill.setAlpha(ghost ? 90 : 200);
                c.drawPath(roof, fill);
                c.drawPath(roof, ring);
                String label = b.optString("label");
                text.setTextSize(10 * dp);
                float tw = text.measureText(label);
                text.setColor(ghost ? Color.WHITE : Color.BLACK);
                c.drawText(label, cx - tw / 2, cy - lift + 4 * dp, text);
            }
        }
    }
    private float[] corners;  // fitted village corners (top, right, bottom, left) as screen fractions; null = use u/v

    void setCorners(float[] k) { corners = k; invalidate(); }

    /** Tile (x, y) on the 44x44 grid -> screen fraction, through the fitted corners (bilinear: exact for the
     *  game's flat isometric view, and forgiving if a corner is a bit off). */
    static float[] toScreen(float[] k, double x, double y) {
        double a = x / 44.0, b = y / 44.0;
        double u = (1 - a) * (1 - b) * k[0] + a * (1 - b) * k[2] + a * b * k[4] + (1 - a) * b * k[6];
        double v = (1 - a) * (1 - b) * k[1] + a * (1 - b) * k[3] + a * b * k[5] + (1 - a) * b * k[7];
        return new float[]{(float) u, (float) v};
    }

    void setElapsed(float e) { elapsed = e; invalidate(); }

    static int color(String kind) {
        switch (kind) {
            case "spell": return Color.rgb(192, 132, 252);
            case "hero": return Color.rgb(34, 197, 94);
            case "siege": return Color.rgb(148, 163, 184);
            default: return Color.rgb(245, 158, 11);
        }
    }

    /** Steps that are "now": started and within NOW_WINDOW; before the timer: the opening drops. */
    static boolean isNow(int t, float elapsed, int firstT) {
        if (elapsed < 0) return t <= firstT + 1;
        return t <= elapsed && elapsed < t + NOW_WINDOW;
    }

    @Override
    protected void onDraw(Canvas c) {
        float w = getWidth(), h = getHeight(), dp = getResources().getDisplayMetrics().density;
        if (guide != null) { drawGuide(c, w, h, dp); return; }
        if (placement != null) { drawPlacement(c, w, h, dp); return; }
        int firstT = steps.length() > 0 ? steps.optJSONObject(0).optInt("t") : 0;
        float pulse = (float) (0.5 + 0.5 * Math.sin(System.currentTimeMillis() / 180.0));
        int labelRow = 0;
        if (corners != null) {  // thin outline of the fitted village, so a shifted camera is easy to spot
            ring.setColor(Color.rgb(56, 189, 248));
            ring.setAlpha(110);
            ring.setStrokeWidth(1.5f * dp);
            for (int i = 0; i < 4; i++) {
                int j = (i + 1) % 4;
                c.drawLine(corners[2 * i] * w, corners[2 * i + 1] * h, corners[2 * j] * w, corners[2 * j + 1] * h, ring);
            }
        }
        for (int i = 0; i < steps.length(); i++) {
            JSONObject s = steps.optJSONObject(i);
            if (s == null || (s.isNull("u") && corners == null)) continue;
            int t = s.optInt("t");
            boolean now = isNow(t, elapsed, firstT);
            float ahead = elapsed < 0 ? t - firstT : t - elapsed;
            boolean soon = !now && ahead > 0 && ahead <= AHEAD;
            if (!now && !soon) continue;
            float x, y;
            if (corners != null) {
                float[] p = toScreen(corners, s.optDouble("x"), s.optDouble("y"));
                x = p[0] * w;
                y = p[1] * h;
            } else {
                x = (float) s.optDouble("u") * w;
                y = (float) s.optDouble("v") * h;
            }
            int col = color(s.optString("kind"));
            float r = (now ? 26 + 8 * pulse : 16) * dp;
            ring.setColor(col);
            ring.setStrokeWidth((now ? 4 : 2) * dp);
            ring.setAlpha(now ? 255 : 140);
            fill.setColor(col);
            fill.setAlpha(now ? 70 : 25);
            c.drawCircle(x, y, r, fill);
            c.drawCircle(x, y, r, ring);
            String unit = s.optString("unit").replace(" Spell", "");
            String label = (s.optInt("count", 1) > 1 ? s.optInt("count") + "× " : "") + unit
                    + (now ? "" : "  in " + Math.round(ahead) + "s");
            text.setTextSize((now ? 15 : 12) * dp);
            float tw = text.measureText(label);
            float ly = y - r - 6 * dp - (labelRow++ % 3) * 18 * dp;  // stagger labels at shared spots
            c.drawRoundRect(x - tw / 2 - 6 * dp, ly - 15 * dp, x + tw / 2 + 6 * dp, ly + 5 * dp, 6 * dp, 6 * dp, textBg);
            text.setColor(now ? Color.WHITE : Color.rgb(209, 213, 219));
            c.drawText(label, x - tw / 2, ly, text);
        }
    }
}
