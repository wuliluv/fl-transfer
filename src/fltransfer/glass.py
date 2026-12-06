"""The glass skin the tkinter window can draw its cards with.

The web window does its glass in CSS, so this module is only here for the legacy tkinter
front end.  It reports itself as unavailable unless the experimental renderer that used to
live here is present, and the window then falls back to flat cards — which is why nothing
else in the program imports it directly.
"""

from __future__ import annotations


def available() -> bool:
    """Whether cards can be painted with a refracted backdrop."""
    return False


def _missing(*_args, **_kwargs):
    raise RuntimeError("这个版本没有打包玻璃渲染，卡片走平面样式")


pane = _missing
card = _missing
base64_of_rgb = _missing
as_base64 = _missing
