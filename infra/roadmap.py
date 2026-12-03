"""Tenant-authorized Purview publication and Fabric SQL verification."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
from uuid import UUID

from azure.identity import AzureCliCredential
import httpx

from infra.deploy import sql


def purview(args, credential):
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,62}", args.account):
        raise SystemExit("Invalid Purview account name")
    mapping = json.loads(args.manifest.read_text())
    inputs = [{"guid": str(UUID(value))} for value in mapping["input_guids"]]
    outputs = [{"guid": str(UUID(value))} for value in mapping["output_guids"]]
    if not inputs or not outputs:
        raise SystemExit("Purview lineage requires existing input and output dataset GUIDs")
    path = f"https://{args.account}.purview.azure.com/datamap/api/atlas/v2"
    token = credential.get_token("https://purview.azure.net/.default").token
    with httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=30) as client:
        params = {"api-version": "2023-09-01"}
        process = {
            "typeName": "Process",
            "attributes": {"qualifiedName": mapping["process_id"], "name": mapping["name"],
                           "inputs": inputs, "outputs": outputs},
        }
        reply = client.post(path + "/entity/bulk", params=params, json={"entities": [process]})
        reply.raise_for_status()
        for column in mapping.get("pii", []):
            guid = str(UUID(column["guid"]))
            field = f"{path}/entity/guid/{guid}/classifications"
            current = client.get(field, params=params)
            current.raise_for_status()
            names = {item["typeName"] for item in current.json().get("list", [])}
            if column["classification"] not in names:
                client.post(field, params=params, json=[{"typeName": column["classification"],
                                                           "propagate": False}]).raise_for_status()
            readback = client.get(field, params=params)
            readback.raise_for_status()
            if column["classification"] not in {item["typeName"] for item in readback.json().get("list", [])}:
                raise SystemExit("Purview classification readback failed")
        for output in outputs:
            result = client.get(f"{path}/lineage/{output['guid']}", params={**params, "direction": "INPUT", "depth": 1})
            result.raise_for_status()
            if not result.json().get("relations"):
                raise SystemExit("Purview lineage readback is empty")
    print("Read back Purview lineage and classifications.")


def fabric(args, credential):
    if not re.fullmatch(r"[A-Za-z0-9-]+\.datawarehouse\.fabric\.microsoft\.com", args.endpoint):
        raise SystemExit("Supply a Fabric warehouse or SQL analytics endpoint")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", args.database):
        raise SystemExit("Supply a warehouse database identifier supported by the governed backend")
    target = {"endpoint": args.endpoint, "database": args.database, "kind": "fabric", "extended_properties": False}
    if not args.manifest_only:
        with closing(sql(args.endpoint, args.database, credential)) as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES")
            print(f"Fabric handshake succeeded. Metadata rows visible: {len(cursor.fetchall())}")
    print(json.dumps(target))


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    map_command = actions.add_parser("purview")
    map_command.add_argument("--account", required=True)
    map_command.add_argument("--manifest", type=Path, required=True)
    fabric_command = actions.add_parser("fabric")
    fabric_command.add_argument("--endpoint", required=True)
    fabric_command.add_argument("--database", required=True)
    fabric_command.add_argument("--manifest-only", action="store_true")
    args = parser.parse_args()
    credential = AzureCliCredential()
    if args.action == "purview":
        purview(args, credential)
    else:
        fabric(args, credential)


if __name__ == "__main__":
    main()
