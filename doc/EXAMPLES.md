# Examples

Example workflows built with [Auxilium Manus](../README.md).

**Config backup workflow** — selects devices from Nautobot, pulls their running and
startup configuration, and commits the backups to a Git repository (with Mattermost
notifications on failure):

![Get Backups workflow: pulls running and startup config from selected devices and pushes the backups to a Git repository](../screenshots/backup-workflow.png)

**Set credentials workflow** — selects devices from Nautobot, reads their configuration,
parses Cisco config, renders a Jinja template to set credentials (and, when the config
context asks for it, remove the other local users), and deploys the result back to the devices (with Mattermost notifications on success or
failure):

![Set credentials workflow: parses device config, sets credentials, removes old users via a Jinja template, and deploys the changes to selected devices](../screenshots/set-credentials.png)

**Set SNMP config workflow** — selects devices from Nautobot, reads their configuration,
parses Cisco config, renders a Jinja template to configure SNMPv3 and remove legacy
SNMPv1 settings, and deploys the result back to the devices (with Mattermost
notifications on success or failure):

![Set SNMP config workflow: configures SNMPv3, removes old SNMPv1 config via a Jinja template, and deploys the changes to selected devices](../screenshots/set-snmp-config.png)

**Check VTY workflow** — selects devices from Nautobot, reads and parses their Cisco
config, and branches on whether the VTY lines are missing an access-class or otherwise
unsecured, posting a Mattermost notification for whichever condition matches:

![Check VTY workflow: parses device config, checks VTY lines for a missing access-class or unsecured configuration, and notifies Mattermost on a match](../screenshots/check-vty.png)
