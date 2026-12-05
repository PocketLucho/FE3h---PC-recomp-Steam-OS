// The Dolphin Blue - Recomp menu look in Dear ImGui draw lists (ui/vnba_theme.h). The colours, the panel, the glow, the
// switch, the slider, the key chips and the selection follow core/ui/vnba/vnba_menu.cpp of
// https://github.com/PocketLucho/Dolphin-Blue---Recomp (Copyright (c) 2026 Pocket_lucho, relicensed MIT for this project
// by its author: panel, text_glow, drawSwitch, drawSlider, chip and the row highlight of drawPages), drawn with ImGui
// shapes instead of the original's CPU canvas.
#include <math.h>
#include <string.h>

#include "imgui_internal.h"   // ImTextCharFromUtf8, ImTextCharToUtf8
#include "ui/vnba_theme.h"

namespace vnba {

const Col kGold = {255, 220, 120}, kAccent = {0, 176, 255}, kHolo = {120, 226, 255}, kText = {226, 238, 246},
          kDim = {124, 154, 178}, kPanelTop = {6, 30, 56}, kPanelBot = {2, 8, 22}, kFrame = {10, 36, 64},
          kBlack = {0, 0, 0}, kWarn = {255, 168, 96};

ImFont *font_body, *font_bold, *font_title;
float S = 1.5f;

static int clamp255(float v) { return v < 0 ? 0 : v > 255 ? 255 : (int)(v + 0.5f); }

ImU32 rgba(Col c, float a) { return IM_COL32(clamp255(c.r), clamp255(c.g), clamp255(c.b), clamp255(a * 255)); }

ImVec4 vec(Col c, float a) { return ImVec4(c.r / 255, c.g / 255, c.b / 255, a); }

void gradient(ImDrawList *dl, int start, ImVec2 p0, ImVec2 p1, ImU32 c0, ImU32 c1) {
    float dx = p1.x - p0.x, dy = p1.y - p0.y, len2 = dx * dx + dy * dy;
    for (int i = start; i < dl->VtxBuffer.Size; i++) {
        ImDrawVert &v = dl->VtxBuffer[i];
        float t = len2 > 0 ? ((v.pos.x - p0.x) * dx + (v.pos.y - p0.y) * dy) / len2 : 0;
        t = t < 0 ? 0 : t > 1 ? 1 : t;
        ImU32 out = 0;
        for (int sh = 0; sh < 32; sh += 8) {
            float a = (float)((c0 >> sh) & 255), b = (float)((c1 >> sh) & 255);
            out |= (ImU32)clamp255(a + (b - a) * t) << sh;
        }
        v.col = out;
    }
}

void rrect_v(ImDrawList *dl, ImVec2 a, ImVec2 b, float rad, ImU32 c0, ImU32 c1) {
    int start = dl->VtxBuffer.Size;
    dl->AddRectFilled(a, b, IM_COL32_WHITE, rad);
    gradient(dl, start, a, ImVec2(a.x, b.y), c0, c1);
}

void rrect_h(ImDrawList *dl, ImVec2 a, ImVec2 b, float rad, ImU32 c0, ImU32 c1) {
    int start = dl->VtxBuffer.Size;
    dl->AddRectFilled(a, b, IM_COL32_WHITE, rad);
    gradient(dl, start, a, ImVec2(b.x, a.y), c0, c1);
}

void tri(ImDrawList *dl, ImVec2 c, float r, int dir, ImU32 col) {
    float tip = c.x + r * dir, back = c.x - r * 0.8f * dir;
    if (dir > 0) dl->AddTriangleFilled(ImVec2(tip, c.y), ImVec2(back, c.y - r * 0.9f), ImVec2(back, c.y + r * 0.9f), col);
    else dl->AddTriangleFilled(ImVec2(tip, c.y), ImVec2(back, c.y + r * 0.9f), ImVec2(back, c.y - r * 0.9f), col);
}

void backdrop(ImDrawList *dl, ImVec2 size) {
    dl->AddRectFilledMultiColor(ImVec2(0, 0), size, IM_COL32(0, 0, 0, 158), IM_COL32(0, 0, 0, 158),
                                IM_COL32(3, 6, 15, 204), IM_COL32(3, 6, 15, 204));
}

void panel(ImDrawList *dl, ImVec2 p, ImVec2 size) {
    ImVec2 q(p.x + size.x, p.y + size.y);
    dl->AddRectFilled(ImVec2(p.x + 6 * S, p.y + 10 * S), ImVec2(q.x + 6 * S, q.y + 10 * S), rgba(kBlack, 0.35f), 18 * S);
    rrect_v(dl, p, q, 16 * S, rgba(kPanelTop, 238 / 255.0f), rgba(kPanelBot, 246 / 255.0f));
    dl->AddRect(p, q, rgba(kHolo, 0.28f), 16 * S, 0, 1.5f * S);
    rrect_h(dl, ImVec2(p.x + 24 * S, p.y), ImVec2(q.x - 24 * S, p.y + 2 * S), 1 * S, rgba(kAccent, 0), rgba(kGold, 0.9f));
}

float text_tracked_w(ImFont *f, float size, const char *s, float track) {
    float w = 0;
    int n = 0;
    for (const char *p = s; *p;) {
        unsigned int c;
        int len = ImTextCharFromUtf8(&c, p, NULL);
        if (len <= 0) break;
        w += f->CalcTextSizeA(size, FLT_MAX, 0, p, p + len).x + track;
        p += len, n++;
    }
    return n ? w - track : 0;
}

float text_tracked(ImDrawList *dl, ImFont *f, float size, ImVec2 pos, const char *s, ImU32 c, float track) {
    if (!track) {
        dl->AddText(f, size, pos, c, s);
        return f->CalcTextSizeA(size, FLT_MAX, 0, s).x;
    }
    float x = pos.x;
    for (const char *p = s; *p;) {
        unsigned int cp;
        int len = ImTextCharFromUtf8(&cp, p, NULL);
        if (len <= 0) break;
        dl->AddText(f, size, ImVec2(floorf(x + 0.5f), pos.y), c, p, p + len);
        x += f->CalcTextSizeA(size, FLT_MAX, 0, p, p + len).x + track;
        p += len;
    }
    return text_tracked_w(f, size, s, track);
}

void glow_text(ImDrawList *dl, ImFont *f, float size, ImVec2 p, const char *s, ImU32 c, ImU32 glow, float track) {
    int rad = (int)(5 * S);
    float ga = ((glow >> IM_COL32_A_SHIFT) & 255) / 255.0f;
    for (int dy = -rad; dy <= rad; dy += 2)
        for (int dx = -rad; dx <= rad; dx += 2) {
            float d = sqrtf((float)(dx * dx + dy * dy));
            if (d > rad || (!dx && !dy)) continue;
            ImU32 g = (glow & ~IM_COL32_A_MASK) | ((ImU32)clamp255(255 * ga * (1 - d / (rad + 1))) << IM_COL32_A_SHIFT);
            text_tracked(dl, f, size, ImVec2(p.x + dx, p.y + dy), s, g, track);
        }
    text_tracked(dl, f, size, p, s, c, track);
    if (f == font_title) text_tracked(dl, f, size, ImVec2(p.x + size / 36.0f, p.y), s, c, track);
}

void switch_at(ImDrawList *dl, float x, float cy, float h, bool on, bool dim) {
    float w = h * 2.18f, y = cy - h / 2;
    x -= w;
    float a = dim ? 0.45f : 1;
    if (on) {
        rrect_h(dl, ImVec2(x, y), ImVec2(x + w, y + h), h / 2, rgba(kAccent, a), rgba(kGold, a));
    } else {
        dl->AddRectFilled(ImVec2(x, y), ImVec2(x + w, y + h), rgba(kFrame, a), h / 2);
        dl->AddRect(ImVec2(x, y), ImVec2(x + w, y + h), rgba(kDim, 0.6f * a), h / 2, 0, 1.5f * S);
    }
    Col knob = on ? Col{255, 250, 235} : kDim;
    dl->AddCircleFilled(ImVec2(on ? x + w - h / 2 : x + h / 2, cy), h / 2 - 4 * S * h / (34 * S), rgba(knob, a));
}

void slider_at(ImDrawList *dl, float x0, float x1, float cy, float frac, bool selected, bool dim) {
    float h = 12 * S * 0.7f, a = dim ? 0.45f : 1;
    frac = frac < 0 ? 0 : frac > 1 ? 1 : frac;
    dl->AddRectFilled(ImVec2(x0, cy - h / 2), ImVec2(x1, cy + h / 2), rgba(kFrame, a), h / 2);
    if (frac > 0)
        rrect_h(dl, ImVec2(x0, cy - h / 2), ImVec2(x0 + (x1 - x0) * frac, cy + h / 2), h / 2, rgba(kAccent, a),
                rgba(kGold, a));
    dl->AddCircleFilled(ImVec2(x0 + (x1 - x0) * frac, cy), 13 * S * 0.7f, rgba(selected ? kGold : kText, a));
}

float chip(ImDrawList *dl, ImVec2 p, float fs, const char *key, const char *label) {
    ImFont *fb = font_bold ? font_bold : ImGui::GetFont(), *fn = font_body ? font_body : ImGui::GetFont();
    float h = fs * 1.34f;
    bool arrows = !strcmp(key, "<>");
    float kw = arrows ? h * 1.75f : fb->CalcTextSizeA(fs, FLT_MAX, 0, key).x + h * 0.56f;
    float r = h * 0.25f;
    dl->AddRectFilled(p, ImVec2(p.x + kw, p.y + h), rgba(kFrame), r);
    dl->AddRect(p, ImVec2(p.x + kw, p.y + h), rgba(kHolo, 0.7f), r, 0, 1.2f * S);
    if (arrows) {
        tri(dl, ImVec2(p.x + h * 0.56f, p.y + h / 2), h * 0.22f, -1, rgba(kHolo));
        tri(dl, ImVec2(p.x + kw - h * 0.56f, p.y + h / 2), h * 0.22f, 1, rgba(kHolo));
    } else {
        float tw = fb->CalcTextSizeA(fs, FLT_MAX, 0, key).x;
        dl->AddText(fb, fs, ImVec2(p.x + (kw - tw) / 2, p.y + (h - fs) / 2), rgba(kHolo), key);
    }
    float lw = fn->CalcTextSizeA(fs, FLT_MAX, 0, label).x;
    dl->AddText(fn, fs, ImVec2(p.x + kw + h * 0.3f, p.y + (h - fs) / 2), rgba(kText, 0.9f), label);
    return kw + h * 0.3f + lw + h * 0.95f;
}

void selection(ImDrawList *dl, ImVec2 a, ImVec2 b, double t) {
    float pulse = 0.75f + 0.25f * sinf((float)t * 4), h = b.y - a.y;
    rrect_h(dl, a, b, 10 * S * 0.7f, rgba(kHolo, 0.16f * pulse + 0.04f), rgba(kHolo, 0.04f));
    float bw = h * 0.09f > 5 * S * 0.7f ? 5 * S * 0.7f : h * 0.09f;
    dl->AddRectFilled(ImVec2(a.x, a.y + h * 0.18f), ImVec2(a.x + bw, b.y - h * 0.18f), rgba(kGold), bw / 2);
}

const char *upper(const char *s, char *out, int n) {
    int o = 0;
    for (const char *p = s; *p && o < n - 4;) {
        unsigned int c;
        int len = ImTextCharFromUtf8(&c, p, NULL);
        if (len <= 0) break;
        p += len;
        if (c >= 'a' && c <= 'z') c -= 32;
        else if ((c >= 0xE0 && c <= 0xFE && c != 0xF7)) c -= 32;   // Latin-1: à..þ except the division sign
        else if (c >= 0x430 && c <= 0x44F) c -= 32;               // Cyrillic а..я
        else if (c >= 0x450 && c <= 0x45F) c -= 80;               // Cyrillic ѐ..џ
        char b[5];
        int l = (int)strlen(ImTextCharToUtf8(b, c));
        memcpy(out + o, b, l);
        o += l;
    }
    out[o] = 0;
    return out;
}

}   // namespace vnba
