"""Assign pre-created Entra app roles to a declared managed identity."""
import argparse
from uuid import UUID

from azure.identity import AzureCliCredential
import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resource-app-id", required=True, type=UUID)
    parser.add_argument("--principal-id", required=True, type=UUID)
    parser.add_argument("--role", required=True)
    args = parser.parse_args()
    token = AzureCliCredential().get_token("https://graph.microsoft.com/.default").token
    with httpx.Client(base_url="https://graph.microsoft.com/v1.0", timeout=30,
                      headers={"Authorization": f"Bearer {token}"}) as client:
        listing = client.get("/servicePrincipals", params={
            "$filter": f"appId eq '{args.resource_app_id}'", "$select": "id,appRoles",
        })
        listing.raise_for_status()
        services = listing.json()["value"]
        if len(services) != 1:
            raise SystemExit("Resource application must be installed in this tenant")
        service = services[0]
        roles = [role["id"] for role in service["appRoles"] if role["value"] == args.role
                 and role["isEnabled"] and "Application" in role["allowedMemberTypes"]]
        if len(roles) != 1:
            raise SystemExit("Resource application must expose the named application role")
        target = {"principalId": str(args.principal_id), "resourceId": service["id"], "appRoleId": roles[0]}
        url = f"/servicePrincipals/{service['id']}/appRoleAssignedTo"

        def assigned():
            next_page = url
            while next_page:
                page = client.get(next_page)
                page.raise_for_status()
                data = page.json()
                if any(all(str(item.get(key)).lower() == value.lower() for key, value in target.items())
                       for item in data["value"]):
                    return True
                next_page = data.get("@odata.nextLink")
                if next_page and not next_page.startswith("https://graph.microsoft.com/v1.0/"):
                    raise SystemExit("Unexpected Graph pagination endpoint")
            return False

        if not assigned():
            response = client.post(url, json=target)
            if response.is_error and not assigned():
                raise SystemExit(f"Graph role assignment failed (HTTP {response.status_code})")
    print("App role assignment verified.")


if __name__ == "__main__":
    main()
