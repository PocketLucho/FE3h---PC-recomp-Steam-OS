// The menu's look, taken from the Dolphin Blue - Recomp menus (https://github.com/PocketLucho/Dolphin-Blue---Recomp,
// core/ui/vnba/vnba_menu.cpp, Copyright (c) 2026 Pocket_lucho, relicensed MIT for this project by its author): deep
// blue panels with an aqua outline and an aqua-to-gold top line, Orbitron titles with a glow, Rajdhani text, gold for
// the selection, switches for on / off rows, gradient bars for sliders and key chips in the footer. Dolphin Blue draws
// them on the CPU into a canvas; here the same shapes go into Dear ImGui draw lists (ui/vnba_theme.cpp).
//
// Sizes are in the layout units of the original, made for 720 lines: S = window height / 720 (menu.cpp sets it).
#pragma once
#include "imgui.h"

namespace vnba {

struct Col { float r, g, b; };
// kAccent is the original's "orange" (sea cyan in Dolphin Blue), kGold the highlight
extern const Col kGold, kAccent, kHolo, kText, kDim, kPanelTop, kPanelBot, kFrame, kBlack, kWarn;

ImU32 rgba(Col c, float a = 1);
ImVec4 vec(Col c, float a = 1);

// The menu's fonts, made by menu.cpp fonts_up (NULL before): body text, bold labels and the title face.
extern ImFont *font_body, *font_bold, *font_title;
extern float S;   // layout unit in pixels

// The vertices added to dl since start take a linear gradient from c0 at p0 to c1 at p1, alpha included.
void gradient(ImDrawList *dl, int start, ImVec2 p0, ImVec2 p1, ImU32 c0, ImU32 c1);
// Rounded rectangles filled with a vertical (rrect_v) or horizontal (rrect_h) gradient.
void rrect_v(ImDrawList *dl, ImVec2 a, ImVec2 b, float rad, ImU32 c0, ImU32 c1);
void rrect_h(ImDrawList *dl, ImVec2 a, ImVec2 b, float rad, ImU32 c0, ImU32 c1);
// Triangle pointing left (-1) or right (+1), centred on c, r its half height.
void tri(ImDrawList *dl, ImVec2 c, float r, int dir, ImU32 col);

// The game under the menu: darkened, with a blue tint towards the bottom.
void backdrop(ImDrawList *dl, ImVec2 size);
// The menu panel: shadow, gradient body, aqua outline and the aqua-to-gold line on its top edge.
void panel(ImDrawList *dl, ImVec2 p, ImVec2 size);
// Text with a soft glow around it; the title face is drawn twice, a little apart, as the original thickens it.
void glow_text(ImDrawList *dl, ImFont *f, float size, ImVec2 p, const char *s, ImU32 c, ImU32 glow, float track = 0);
// Text with tracking (extra space after each glyph); returns its width.
float text_tracked(ImDrawList *dl, ImFont *f, float size, ImVec2 p, const char *s, ImU32 c, float track);
float text_tracked_w(ImFont *f, float size, const char *s, float track);
// An on / off switch h high whose right edge is x, vertical centre cy.
void switch_at(ImDrawList *dl, float x, float cy, float h, bool on, bool dim);
// A slider bar from x0 to x1 at vertical centre cy, filled to frac (0..1).
void slider_at(ImDrawList *dl, float x0, float x1, float cy, float frac, bool selected, bool dim);
// A key chip ("A", "Esc", "<>" for the two arrows) and its label at font size fs; returns the width taken with the gap
// after it.
float chip(ImDrawList *dl, ImVec2 p, float fs, const char *key, const char *label);
// The highlight of the selected row, pulsing with time t (seconds).
void selection(ImDrawList *dl, ImVec2 a, ImVec2 b, double t);
// s in capitals (Latin-1 and Cyrillic), as the original's titles; out holds n bytes.
const char *upper(const char *s, char *out, int n);

}   // namespace vnba
