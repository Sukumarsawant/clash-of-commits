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

    private float[] corners;  // fitted village corners (top, right, bottom, left) as screen fractions; null = use u/v

    void setSteps(JSONArray s) { steps = s; invalidate(); }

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
