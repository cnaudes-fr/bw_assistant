from bw_cartography.connection.rfc_client import RFCClient
import yaml

with open("config/config.yaml") as f:
    config = yaml.safe_load(f)

with RFCClient(config["sap"]["rfc"]) as rfc:
    result = rfc.call("ZAOSAPCON_PING")
    print("Version :", result.get("EV_VERSION"))
    print("Système :", result.get("EV_SYSTEM_ID"))
    print("OK      :", result.get("EV_OK"))
    for msg in result.get("ET_MSG", []):
        print(f"[{msg['MSGTYPE']}] {msg['MSGTEXT']}")