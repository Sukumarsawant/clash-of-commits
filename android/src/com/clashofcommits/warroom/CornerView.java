package com.clashofcommits.warroom;

import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.view.MotionEvent;
import android.view.View;

/**
 * Full-screen layer for fitting the village: a diamond with 4 draggable corners (top, right, bottom, left)
 * that the player lines up with the edge of the grass. Dragging the centre dot moves the whole diamond.
 * Corners are screen fractions [u0,v0, u1,v1, u2,v2, u3,v3]. Only reads touches on itself; never touches the game.
 */
public class CornerView extends View {
    static final String[] NAMES = {"TOP", "RIGHT", "BOTTOM", "LEFT"};
    private final float[] c = new float[8];
    private int drag = -1;          // 0..3 a corner, 4 = whole diamond
    private float lastX, lastY;
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint shade = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint knob = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);

    public CornerView(Context ctx, float[] corners) {
        super(ctx);
        System.arraycopy(corners, 0, c, 0, 8);
        line.setStyle(Paint.Style.STROKE);
        line.setColor(Color.rgb(56, 189, 248));
        shade.setColor(Color.argb(40, 56, 189, 248));
        text.setColor(Color.WHITE);
        text.setTypeface(Typeface.DEFAULT_BOLD);
    }

    float[] corners() { return c.clone(); }

    /** Where the village corners sit when fully zoomed out on a 16:9 screen (measured on LDPlayer 1600x900):
     *  left/right on screen, top/bottom right at the screen edge. */
    static float[] defaults() { return new float[]{0.50f, 0.10f, 0.83f, 0.48f, 0.50f, 0.90f, 0.20f, 0.50f}; }

    /** The corners to use everywhere (guide marks, ghost base, attack): the ones the player fitted and locked,
     *  else the defaults. */
    static float[] saved(android.content.Context c) {
        float[] k = decode(Api.prefs(c).getString("corners", ""));
        return k != null ? k : defaults();
    }

    static String encode(float[] k) {
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < 8; i++) b.append(i > 0 ? "," : "").append(k[i]);
        return b.toString();
    }

    static float[] decode(String s) {
        try {
            String[] p = s.split(",");
            if (p.length != 8) return null;
            float[] k = new float[8];
            for (int i = 0; i < 8; i++) k[i] = Float.parseFloat(p[i]);
            return k;
        } catch (Exception e) {
            return null;
        }
    }

    @Override
    protected void onDraw(Canvas cv) {
        float w = getWidth(), h = getHeight(), dp = getResources().getDisplayMetrics().density;
        Path p = new Path();
        p.moveTo(c[0] * w, c[1] * h);
        for (int i = 1; i < 4; i++) p.lineTo(c[2 * i] * w, c[2 * i + 1] * h);
        p.close();
        cv.drawPath(p, shade);
        line.setStrokeWidth(2.5f * dp);
        cv.drawPath(p, line);
        text.setTextSize(12 * dp);
        for (int i = 0; i < 4; i++) {
            float x = c[2 * i] * w, y = c[2 * i + 1] * h;
            knob.setColor(drag == i ? Color.rgb(250, 204, 21) : Color.rgb(56, 189, 248));
            cv.drawCircle(x, y, 13 * dp, knob);
            knob.setColor(Color.WHITE);
            cv.drawCircle(x, y, 4 * dp, knob);
            float tw = text.measureText(NAMES[i]);
            float ty = i == 0 ? y + 30 * dp : i == 2 ? y - 20 * dp : y - 18 * dp;
            cv.drawText(NAMES[i], x - tw / 2, ty, text);
        }
        float[] m = middle();
        knob.setColor(drag == 4 ? Color.rgb(250, 204, 21) : Color.argb(200, 255, 255, 255));
        cv.drawCircle(m[0] * w, m[1] * h, 9 * dp, knob);
        String hint = "Set the guides once: drag the corners onto the village corners, then tap ✔ SAVE GUIDES";
        text.setTextSize(13 * dp);
        float tw = text.measureText(hint);
        knob.setColor(Color.argb(170, 0, 0, 0));
        cv.drawRoundRect(w / 2 - tw / 2 - 8 * dp, h - 34 * dp, w / 2 + tw / 2 + 8 * dp, h - 10 * dp, 6 * dp, 6 * dp, knob);
        cv.drawText(hint, w / 2 - tw / 2, h - 17 * dp, text);
    }

    private float[] middle() {
        return new float[]{(c[0] + c[2] + c[4] + c[6]) / 4, (c[1] + c[3] + c[5] + c[7]) / 4};
    }

    @SuppressLint("ClickableViewAccessibility")
    @Override
    public boolean onTouchEvent(MotionEvent e) {
        float w = getWidth(), h = getHeight(), reach = 40 * getResources().getDisplayMetrics().density;
        float x = e.getX(), y = e.getY();
        switch (e.getAction()) {
            case MotionEvent.ACTION_DOWN:
                drag = -1;
                float best = reach;
                for (int i = 0; i < 4; i++) {
                    float d = (float) Math.hypot(x - c[2 * i] * w, y - c[2 * i + 1] * h);
                    if (d < best) { best = d; drag = i; }
                }
                float[] m = middle();
                if (drag < 0 && Math.hypot(x - m[0] * w, y - m[1] * h) < reach) drag = 4;
                lastX = x; lastY = y;
                invalidate();
                return true;
            case MotionEvent.ACTION_MOVE:
                if (drag >= 0 && drag < 4) {
                    c[2 * drag] = clamp(x / w);
                    c[2 * drag + 1] = clamp(y / h);
                } else if (drag == 4) {
                    float du = (x - lastX) / w, dv = (y - lastY) / h;
                    for (int i = 0; i < 4; i++) { c[2 * i] = clamp(c[2 * i] + du); c[2 * i + 1] = clamp(c[2 * i + 1] + dv); }
                }
                lastX = x; lastY = y;
                invalidate();
                return true;
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                drag = -1;
                invalidate();
                return true;
        }
        return false;
    }

    private static float clamp(float v) { return Math.max(0f, Math.min(1f, v)); }
}
