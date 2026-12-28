from openpilot.common.local_network import wifi_address
from openpilot.selfdrive.ui.mici.widgets.button import GreyBigButton
from openpilot.selfdrive.ui.mici.widgets.qr import QR
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller


class DriveViewPageMici(NavScroller):
  """A QR code that opens PitStop's drive view on a phone. The address is read when the page opens."""

  def __init__(self):
    super().__init__()
    phone = gui_app.texture("icons_mici/settings/device/phone.png", 85, 64)
    address = wifi_address()
    if not ui_state.params.get_bool("PitStopEnabled"):
      widgets = [GreyBigButton("pitstop is off", "turn on pitstop first, on the page before this one", phone)]
    elif address is None:
      widgets = [GreyBigButton("no network", "connect this comma to wi-fi, or turn on its hotspot", phone)]
    else:
      qr = QR(f"http://{address}/drive")
      self._scroller.scroll_indicator_start_after = qr
      widgets = [
        qr,
        GreyBigButton("drive view on\nyour phone", f"{address}/drive", phone),
        GreyBigButton("", "scan with a phone on the same wi-fi or hotspot."),
        GreyBigButton("", "in the tesla: join this comma's hotspot, then open 100.100.0.1/drive in the browser."),
      ]
    self._scroller.add_widgets(widgets)
