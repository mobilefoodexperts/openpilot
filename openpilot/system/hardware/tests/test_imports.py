def test_the_program_that_starts_everything_loads():
  from openpilot.system.hardware import hardwared
  assert hardwared.hardware_thread
