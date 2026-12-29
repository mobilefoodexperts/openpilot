import raylib_nb as rl

from openpilot.selfdrive.ui.mici.widgets.button import BigButton, GreyBigButton
from openpilot.selfdrive.ui.mici.widgets.qr import QR
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets.scroller import NavScroller
from openpilot.system.webrtc.opview_web import Installer, app_url, installed_version


class RiViewPageMici(NavScroller):
  """RiView on a phone: a QR code of the app's address on this comma, and the app's download"""

  def __init__(self):
    super().__init__()
    self._installer = Installer()
    self._version, self._version_read = installed_version(), rl.get_time()
    phone = gui_app.texture("icons_mici/settings/device/phone.png", 85, 64)

    self._download = BigButton("download\nriview")
    self._download.set_click_callback(self._installer.start)
    self._download.set_enabled(lambda: not self._installer.busy)

    steps = BigButton("pwa\ninstructions", "setting up a phone")
    steps.set_click_callback(self._show_steps)

    # shortcut: the address is read when the page opens; reopen it after the comma changes network
    url = app_url()
    if url:
      qr = QR(url)
      self._scroller.scroll_indicator_start_after = qr
      intro = [qr, GreyBigButton("riview on\nyour phone", url.removeprefix("http://"), phone)]
    else:
      intro = [GreyBigButton("no network", "connect this comma to wi-fi or a phone's hotspot", phone)]
    self._scroller.add_widgets([
      self._download,  # first: the phone can't open riview until the comma has downloaded it
      *intro,
      steps,
    ])

  def _show_steps(self):
    page = NavScroller()
    page._scroller.add_widgets([
      GreyBigButton("", "scan with your phone on the same wi-fi or hotspot, then install the certificate it offers."),
      GreyBigButton("", "install it in settings > general > vpn & device management."),
      GreyBigButton("", "then trust it in settings > general > about > certificate trust settings."),
      GreyBigButton("", "open riview from that page, then share > add to home screen."),
    ])
    gui_app.push_widget(page)

  def _update_state(self):
    super()._update_state()
    if rl.get_time() - self._version_read > 1.:  # it is a file
      self._version, self._version_read = installed_version(), rl.get_time()
    version = self._version
    self._download.set_text("downloading..." if self._installer.busy else ("download\nriview" if version is None else "update\nriview"))
    self._download.set_value(self._installer.status.lower() or ("not downloaded" if version is None else f"version {version}".strip()))
