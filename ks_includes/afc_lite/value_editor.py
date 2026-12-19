"""Touch input and validation shared by spool forms and lane control.

The caller owns navigation, printer session checks and any command dispatch.
"""

import logging
import re

from gi.repository import Gtk

from . import afc_data


class ValueEditor:
    def __init__(self, panel, swatch, on_apply):
        self.panel = panel
        self.field = None
        self.page = page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        page.get_style_context().add_class("afc-page")
        self.title = panel._make_section_header("")
        page.pack_start(self.title, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self.entry = Gtk.Entry()
        self.entry.connect("activate", on_apply)
        self.entry.connect("button-release-event", self._value_keyboard)
        self.entry.connect("changed", self._preview_color)
        self.swatch = swatch
        row.pack_start(self.swatch, False, False, 0)
        row.pack_start(self.entry, True, True, 0)
        btn = panel._make_choice_button("Apply")
        btn.set_hexpand(False)
        btn.set_size_request(80, 42)
        btn.connect("clicked", on_apply)
        row.pack_start(btn, False, False, 0)
        page.pack_start(row, False, False, 0)
        self._rgb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.channels = []
        self._sync_rgb = False
        if hasattr(Gtk, "Scale"):
            self.entry.set_width_chars(8)
            for name in "RGB":
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                channel = Gtk.Label(label=name)
                channel.set_width_chars(2)
                row.pack_start(channel, False, False, 0)
                scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 255, 1)
                scale.set_value_pos(Gtk.PositionType.RIGHT)
                scale.set_size_request(-1, 40)
                scale.connect("value-changed", self._rgb_changed)
                self.channels.append(scale)
                row.pack_start(scale, True, True, 0)
                self._rgb.pack_start(row, True, True, 0)
        self._rgb.get_style_context().add_class("afc-rgb")
        self._rgb_scroll = Gtk.ScrolledWindow()
        self._rgb_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._rgb_scroll.set_min_content_height(40)
        self._rgb_scroll.add(self._rgb)
        page.pack_start(self._rgb_scroll, True, True, 0)

    def _value_keyboard(self, *_):
        if hasattr(self.panel._screen, "show_keyboard"):
            try:
                self.panel._set_visible(self._rgb_scroll, False)
                self.panel._screen.show_keyboard(entry=self.entry, close_cb=self._close_value_keyboard)
            except Exception as exc:
                logging.debug("AFC Touch show_keyboard failed: %s", exc)
                self._close_value_keyboard()
        return False

    def _close_value_keyboard(self, *_):
        self.panel._remove_keyboard_safe()
        if self.field == "color":
            self.panel._set_visible(self._rgb_scroll, True)
            self._rgb_scroll.show_all()

    def _rgb_changed(self, *_):
        if not self._sync_rgb:
            self.entry.set_text("#" + "".join(f"{round(s.get_value()):02X}" for s in self.channels))

    def _preview_color(self, *_):
        if self.field != "color":
            return
        color = afc_data.custom_color(self.entry.get_text())
        self.swatch.set_color(color or "#808080")
        if color:
            self._sync_rgb = True
            for index, scale in enumerate(self.channels):
                scale.set_value(int(color[1 + 2 * index:3 + 2 * index], 16))
            self._sync_rgb = False

    def begin(self, field, initial=""):
        self.field = field
        self.title.set_text({
            "distance": "Distance · 1–50 mm",
            "weight": "Remaining weight (g)",
            "material": "Material · 1–16 chars",
            "color": "Color · HEX or R,G,B",
        }[field])
        self.panel._set_visible(self.swatch, field == "color")
        self.panel._set_visible(self._rgb_scroll, field == "color")
        self._rgb_scroll.show_all()
        if hasattr(self.entry, "set_input_purpose"):
            purpose = Gtk.InputPurpose.DIGITS if field in ("weight", "distance") else Gtk.InputPurpose.FREE_FORM
            self.entry.set_input_purpose(purpose)
        self.entry.set_text(initial)
        if field != "color":
            self._value_keyboard()

    def read(self, *, minimum_weight=1):
        """Return the normalized value, or show a correction and return None."""
        field = self.field
        value = self.entry.get_text().strip()
        if field == "material":
            value = value.upper()
            if not afc_data.valid_material(value):
                self.title.set_text("1–16 of A–Z, 0–9, ._+-")
                return None
        elif field == "color":
            value = afc_data.custom_color(value)
            if not value:
                self.title.set_text("#FF8000 or 255,128,0")
                return None
        else:
            low = minimum_weight if field == "weight" else 1
            high = 50 if field == "distance" else 10000
            if not re.fullmatch(r"[0-9]{1,5}", value) or not low <= int(value) <= high:
                unit = "mm" if field == "distance" else "g"
                self.title.set_text(f"Enter {low}–{high} {unit}")
                return None
            value = int(value)
        return value
