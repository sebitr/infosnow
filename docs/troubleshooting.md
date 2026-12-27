# Troubleshooting

## The sensors are unavailable

The source could not be reached, or its report was damaged. The integration tries again at
the next poll. After a day, Home Assistant shows a repair notice.

| | Switzerland | Other countries |
|---|---|---|
| Source | [InfoSnow](https://www.infosnow.ch/) | [LiftRadar](https://liftradar.eu/) |
| Next poll | After 10 minutes, unless you changed it | After an hour |

Open the website of the source and check whether your resort still has a report. If it does
and the sensors stay unavailable for more than a day, remove the resort and add it again.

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

Only Swiss resorts have two. The resort enters **Avalanche risk degree** by hand. Rely on
**SLF avalanche danger**.

## The avalanche danger disappears

The bulletin ended and there is no new one yet. The level goes two hours after the end, or
four hours if [LiftRadar passes it on](sensors.md#avalanche-danger-by-country).

## Report a problem

[Open an issue](https://github.com/sebitr/infosnow/issues) with the diagnostics: go to
**Settings > Devices & services > InfoSnow**, open the menu of the resort and choose
**Download diagnostics**. The file holds the public report and the name and settings of your
entry. Home Assistant adds its version and a list of your custom integrations. Read it
before you post it, because issues are public.
