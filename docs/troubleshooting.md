# Troubleshooting

## The sensors are unavailable

InfoSnow could not be reached, or its page was damaged. The integration tries again at the
next poll, every 10 minutes by default. After a day, Home Assistant shows a repair notice.

Outside Switzerland the same goes for [LiftRadar](https://liftradar.eu/), which is asked
once an hour.

Open [infosnow.ch](https://www.infosnow.ch/) and check whether your resort still has a
report. If it does and the sensors stay unavailable for more than a day, remove the resort
and add it again.

## Everything is unknown or closed

Check the **Report updated** sensor. Some resorts leave last season's report online. When
it is more than a week old, nothing counts as open, and snow depths, hours and the resort's
avalanche level are unknown.

A few resorts, such as Parsenn and Jakobshorn, do not say when they last changed their
report. There, the same happens when no status and no snow depth has changed for a week.

Outside Switzerland, the values are also unknown when the resort sent no report to
LiftRadar, or when LiftRadar has not read it for two days.

## A single lift or slope is unavailable

The resort no longer lists it. It comes back by itself when the resort does. Two lifts
with the same name and type are both unavailable while one of them is missing, because
nothing says which one is left.

Outside Switzerland, all of them are unavailable while LiftRadar does not publish its list.

## The two avalanche levels differ

The resort enters one of them by hand. Rely on **SLF avalanche danger**. It disappears two
hours after the bulletin ends, if there is no new one. A level that LiftRadar passes on
disappears after four hours.

## Report a problem

[Open an issue](https://github.com/sebitr/infosnow/issues) with the diagnostics: go to
**Settings > Devices & services > InfoSnow**, open the menu of the resort and choose
**Download diagnostics**. The file holds the public report and the name and settings of your
entry. Home Assistant adds its version and a list of your custom integrations. Read it
before you post it, because issues are public.
