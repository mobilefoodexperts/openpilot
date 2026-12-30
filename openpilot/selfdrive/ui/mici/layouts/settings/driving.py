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
                                  description="Below 20 mph only: before a corner the blinker makes the turn, at the right moment " +
                                              "and at 15 mph or less. From 20 mph up it changes nothing.")
    stronger_turns = BigParamControl("stronger turns (alpha)", "TurnPlanFollow",
                                     description="Steers more into a turn you signaled for when the car turns too wide or gives up halfway. " +
                                                 "Below 18 mph. Not driven on a Tesla yet.")
    corner_guard = BigParamControl("check corners on the map", "CornerGuard",
                                   description="Right after a corner the car does not start another turn to the same side when the map has no street there. " +
                                               "Needs the downloaded maps. Below 20 mph.")
    late_turn = BigParamControl("help late turns (alpha)", "LateTurnHelp",
                                description="Steers more into a turn you signaled for when the map says it starts too late. Your hands on the wheel end it. " +
                                            "Below 15 mph. Needs the downloaded maps. Not driven yet.")
    turn_rails = BigParamControl("turn guard rails (alpha)", "TurnGuardRails",
                                 description="In a left turn you signaled for, keeps the car from turning in too early, too wide or too far, by the map. " +
                                             "Steering yourself ends it until the next blinker. Below 20 mph, needs the downloaded maps. " +
                                             "Not road-tested.")
    corner_memory = BigParamControl("remember corners (alpha)", "CornerMemory",
                                    description="Learns how you drive corners by hand and checks if it knows them again. It only watches and never steers. " +
                                                "Stays on this device. Starts with the next drive.")
    eyes = BigParamControl("eyes", "OnroadEyes", description="Shows a pair of eyes instead of the road picture. Alerts and your set speed stay.")
    self._set_speed_assist = BigParamControl("set speed assist (alpha)", "SetSpeedAssist",
                                             description="Gets you up to your set speed when the driving model holds back.")
    self._follow_buffer = BigParamControl("closer following gap (alpha)", "FollowBufferReduced",
                                          description="Follows about 10 ft (3 m) closer. The full gap comes back when the car ahead brakes hard.")

    # the turn guard rails do the job of these two. They only show up where somebody has them on, to switch them off
    older = [w for w, name in ((stronger_turns, "TurnPlanFollow"), (late_turn, "LateTurnHelp")) if ui_state.params.get_bool(name)]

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
      corner_guard,
      *older,
      turn_rails,
      corner_memory,
      self._set_speed_assist,
      self._follow_buffer,
      enable_openpilot,
    ])

    # Toggle lists
    self._refresh_toggles = (
      ("IsLdwEnabled", ldw_toggle),
      ("AlwaysShowSetSpeed", always_set_speed),
      ("LaneGuardEnabled", self._lane_guard),
      ("WideTurns", wide_turns),
      ("RouteTurns", route_turns),
      ("TurnPlanFollow", stronger_turns),
      ("CornerGuard", corner_guard),
      ("LateTurnHelp", late_turn),
      ("TurnGuardRails", turn_rails),
      ("CornerMemory", corner_memory),
      ("OnroadEyes", eyes),
      ("SetSpeedAssist", self._set_speed_assist),
      ("FollowBufferReduced", self._follow_buffer),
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

    # Refresh toggles from params to mirror external changes
    for key, item in self._refresh_toggles:
      item.set_checked(ui_state.params.get_bool(key))
