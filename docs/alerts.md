# Alerts

Import a blueprint, then select **Create automation** and fill in the form.

## Powder alert

Checks the fresh snow at a set time, and tells you when there is enough. The message can
include the avalanche danger and the number of open lifts.

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fpowder_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the powder alert blueprint" height="40"></a>

For an alert the evening before, choose the **SLF new snow forecast** sensor and a time
after 17:00, when the new bulletin comes out.

## Opening alert

Tells you when a lift, slope or connection opens. Turn on its sensor first if it is
[still off](sensors.md#turn-on-single-lifts-and-slopes).

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fopening_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the opening alert blueprint" height="40"></a>

## The notification

In **What to do**, add the action that notifies you, and use the texts that the
blueprint prepares:

```yaml
action: notify.mobile_app_your_phone
data:
  title: "{{ title }}"
  message: "{{ message }}"
```

A powder alert then reads: "22 cm of fresh snow. Avalanche danger 3 of 5. 18 of 33 lifts
open."
