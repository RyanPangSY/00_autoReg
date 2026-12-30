"""Machine booking pages supported by AutoReg."""

MACHINES = (
    {
        "id": "innowingwaterjet",
        "name": "ProtoMAX abrasive waterjet cutting machine",
        "url": "https://innowingwaterjet.ycb.me",
    },
    {
        "id": "innowingcncmilling",
        "name": "CNC milling machine",
        "url": "https://innowingcncmilling.ycb.me",
    },
    {
        "id": "innowinglathe",
        "name": "Lathe machine",
        "url": "https://innowinglathe.ycb.me",
    },
)

MACHINE_BY_ID = {item["id"]: item for item in MACHINES}
