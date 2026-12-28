from openpilot.cereal import log

from openpilot.system.ui.widgets.scroller import NavScroller
from openpilot.selfdrive.ui.mici.widgets.button import BigParamControl, BigMultiParamToggle
from openpilot.system.ui.lib.application import gui_app
from openpilot.selfdrive.ui.layouts.settings.common import restart_needed_callback
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.mici.layouts.settings.initial_cruise_speed import InitialCruiseSpeedButton

PERSONALITY_TO_INT = log.LongitudinalPersonality.schema.enumerants


class DrivingLayoutMici(NavScroller):
  def __init__(self):
    super().__init__()

    self._personality_toggle = BigMultiParamToggle("driving personality", "LongitudinalPersonality", ["aggressive", "standard", "relaxed"],
                                                   description="Standard is recommended.\n" +
                                                               "Aggressive follows closer, with firmer gas and braking.\n" +
                                                               "Relaxed follows at the same distance as Standard, with gentler acceleration.\n" +
                                                               "Use the steering wheel distance button on supported cars.")
    self._initial_cruise_speed = InitialCruiseSpeedButton()
    self._initial_cruise_speed.set_visible(lambda: ui_state.CP is not None and ui_state.has_longitudinal_control and not ui_state.CP.pcmCruise)
    ldw_toggle = BigParamControl("lane departure warnings", "IsLdwEnabled",
                                 description="Warn when you drift across a detected lane line.\n" +
                                             "Only above 31 mph (50 km/h), with no turn signal.")
    always_on_dm_toggle = BigParamControl("always-on driver monitor", "AlwaysOnDM", description="Monitor the driver even when sunnypilot is not engaged.")
    enable_openpilot = BigParamControl("enable sunnypilot", "OpenpilotEnabledToggle", toggle_callback=restart_needed_callback,
                                       description="Enable to use sunnypilot driver assistance.\n" +
                                                   "Disable to use your car's stock driver assistance.")

    always_set_speed = BigParamControl("always show set speed", "AlwaysShowSetSpeed", description="Keep your set speed on the driving screen.")
    self._lane_guard = BigParamControl("lane guard (alpha)", "LaneGuardEnabled",
                                       description="Nudges the car back when its body gets close to a lane line in a curve, or to the road edge. " +
                                                   "Off while Blendful is on.")
    wide_turns = BigParamControl("wider turns (alpha)", "WideTurns",
                                 description="Takes tight turns a few inches wider, because the back wheels cut inside.")
    route_turns = BigParamControl("smarter turns (alpha)", "RouteTurns",
                                  description="Before a corner the blinker makes the turn instead of changing lanes. " +
                                              "With a route set, the car also slows down for it by itself.")
    stop_signs = BigParamControl("stop sign warning (alpha)", "StopSignWarning",
                                 description="Warns of stop signs and traffic lights on the map. Only warns: you brake. " +
                                             "It does not know if a light is red, and many signs are missing.")
    eyes = BigParamControl("eyes", "OnroadEyes", description="Shows a pair of eyes instead of the road picture. Alerts and your set speed stay.")
    self._set_speed_assist = BigParamControl("set speed assist (alpha)", "SetSpeedAssist",
                                             description="Gets you up to your set speed when the driving model holds back.")
    self._follow_buffer = BigParamControl("closer following gap (alpha)", "FollowBufferReduced",
                                          description="Follows about 10 ft (3 m) closer. The full gap comes back when the car ahead brakes hard.")

    self._blinker_turns = BigParamControl("blinker turns", "LaneTurnDesire",
                                          description="At 20 mph or below, your blinker tells the driving model to turn that way at the corner. Without this " +
                                                      "it only changes lanes. Something beside the car holds the turn: look, then nudge the wheel. " +
                                                      "Keep your hands light: a steady push gives you the wheel back.")
    self._turn_slowdown = BigParamControl("slow for turns (alpha)", "TurnSlowdown",
                                          description="With blinker turns: once you signal at 20 mph or below, slows to 15 mph, or down to 10 for a tight " +
                                                      "corner, then speeds back up. Needs alpha longitudinal. The gas or blinker off ends it. " +
                                                      "It can't see cross traffic or people.")
    self._stronger_turns = BigParamControl("stronger turns (alpha)", "TurnPlanFollow",
                                           description="Steers more into signaled turns below 18 mph when the car turns too wide or gives up halfway. " +
                                                       "Not driven on a Tesla yet.")
    self._route_turns = BigParamControl("route turns (alpha)", "NavTurnDesire",
                                        description="Makes the turns on your route when you confirm each one with the blinker: signal when the comma " +
                                                    "asks and keep it on. Slows to 15 mph, or down to 10 for a tight corner. Smarter turns then only " +
                                                    "has the turns without a route. Needs navigation and alpha longitudinal. It can't see cross " +
                                                    "traffic or people: check that it's clear, hands on the wheel, foot over the brake. Blinker " +
                                                    "off calls it off until Turning shows. After that, steer or brake.")

    self._scroller.add_widgets([
      self._personality_toggle,
      self._initial_cruise_speed,
      always_on_dm_toggle,
      ldw_toggle,
      always_set_speed,
      eyes,
      self._lane_guard,
      wide_turns,
      route_turns,
      stop_signs,
      self._set_speed_assist,
      self._follow_buffer,
      self._blinker_turns,
      self._turn_slowdown,
      self._stronger_turns,
      self._route_turns,
      enable_openpilot,
    ])

    # Toggle lists
    self._refresh_toggles = (
      ("IsLdwEnabled", ldw_toggle),
      ("AlwaysShowSetSpeed", always_set_speed),
      ("LaneGuardEnabled", self._lane_guard),
      ("WideTurns", wide_turns),
      ("RouteTurns", route_turns),
      ("StopSignWarning", stop_signs),
      ("OnroadEyes", eyes),
      ("SetSpeedAssist", self._set_speed_assist),
      ("FollowBufferReduced", self._follow_buffer),
      ("LaneTurnDesire", self._blinker_turns),
      ("TurnSlowdown", self._turn_slowdown),
      ("TurnPlanFollow", self._stronger_turns),
      ("NavTurnDesire", self._route_turns),
      ("AlwaysOnDM", always_on_dm_toggle),
      ("OpenpilotEnabledToggle", enable_openpilot),
    )

    enable_openpilot.set_enabled(lambda: not ui_state.engaged)
    always_on_dm_toggle.set_enabled(not ui_state.params.get_bool("AlwaysOnDMLock"))

    if ui_state.params.get_bool("ShowDebugInfo"):
      gui_app.set_show_touches(True)
      gui_app.set_show_fps(True)

    ui_state.add_engaged_transition_callback(self._update_toggles)

  def _update_state(self):
    super()._update_state()

    if ui_state.sm.updated["selfdriveState"]:
      personality = PERSONALITY_TO_INT[ui_state.sm["selfdriveState"].personality]
      if personality != ui_state.personality and ui_state.started:
        self._personality_toggle.set_value(self._personality_toggle._options[personality])
      ui_state.personality = personality

  def show_event(self):
    super().show_event()
    self._update_toggles()

  def _update_toggles(self):
    ui_state.update_params()
    self._initial_cruise_speed.refresh()

    if ui_state.CP is not None:
      self._personality_toggle.set_visible(ui_state.has_longitudinal_control)
      self._set_speed_assist.set_visible(ui_state.has_longitudinal_control)
      self._follow_buffer.set_visible(ui_state.has_longitudinal_control)
      self._turn_slowdown.set_visible(ui_state.has_longitudinal_control)

    # Refresh toggles from params to mirror external changes
    for key, item in self._refresh_toggles:
      item.set_checked(ui_state.params.get_bool(key))
