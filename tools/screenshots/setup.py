later(600, lambda: w.view.set_visible_child_name("systems"))
later(1200, lambda: w.station_dash.tab["setup"].set_active(True))
later(2600, lambda: shot("systems-setup"))
