import logging

from checkmk_sync.exceptions import CheckMKAPIError

logger = logging.getLogger(__name__)


class _HostsMixin:
    def get_all_hosts(
        self,
        effective_attributes: bool = False,
        include_links: bool = False,
        site: str = None,
        columns: list[str] = None,
    ) -> dict:
        params = {
            "effective_attributes": effective_attributes,
            "include_links": include_links,
        }

        if site:
            params["site"] = site
        if columns:
            params["columns"] = columns

        params = {k: v for k, v in params.items() if v is not None}

        response = self._make_request(
            "GET", "domain-types/host_config/collections/all", params=params
        )
        return self._handle_response(response)

    def get_host(self, hostname: str, effective_attributes: bool = False) -> dict:
        params = {"effective_attributes": effective_attributes}

        response = self._make_request("GET", f"objects/host_config/{hostname}", params=params)
        result = self._handle_response(response)

        return result

    def create_host(
        self,
        hostname: str,
        folder: str = "/",
        attributes: dict = None,
        bake_agent: bool = False,
    ) -> dict:
        if attributes is None:
            attributes = {}

        json_data = {"host_name": hostname, "folder": folder, "attributes": attributes}
        params = {"bake_agent": bake_agent}

        response = self._make_request(
            "POST",
            "domain-types/host_config/collections/all",
            params=params,
            json_data=json_data,
        )
        return self._handle_response(response, request_body=json_data)

    def update_host(self, hostname: str, attributes: dict, etag: str = None) -> dict:
        """Set the given attributes and leave every other attribute of the host alone.

        ``update_attributes`` merges; ``attributes`` would replace the whole set and delete what the
        mapping does not emit (parents, labels, tag_agent, ...). To delete a key use
        :meth:`remove_host_attributes`.
        """
        if etag is None:
            etag = self.get_host_etag(hostname)

        json_data = {"update_attributes": attributes}

        response = self._make_request(
            "PUT", f"objects/host_config/{hostname}", json_data=json_data, etag=etag
        )
        return self._handle_response(response, request_body=json_data)

    def delete_host(self, hostname: str) -> bool:
        response = self._make_request("DELETE", f"objects/host_config/{hostname}")
        self._handle_response(response)
        return True

    def move_host(self, hostname: str, target_folder: str) -> dict:
        etag = self.get_host_etag(hostname)
        json_data = {"target_folder": target_folder}
        headers = {"If-Match": etag}

        response = self._make_request(
            "POST",
            f"objects/host_config/{hostname}/actions/move/invoke",
            json_data=json_data,
            headers=headers,
        )
        return self._handle_response(response)

    def rename_host(self, hostname: str, new_hostname: str) -> dict:
        json_data = {"new_name": new_hostname}

        response = self._make_request(
            "POST",
            f"objects/host_config/{hostname}/actions/rename/invoke",
            json_data=json_data,
        )
        return self._handle_response(response)

    def bulk_create_hosts(self, hosts: list[dict]) -> dict:
        json_data = {"entries": hosts}

        response = self._make_request(
            "POST",
            "domain-types/host_config/actions/bulk-create/invoke",
            json_data=json_data,
        )
        return self._handle_response(response)

    def bulk_update_hosts(self, hosts: dict) -> dict:
        json_data = {"entries": hosts}

        response = self._make_request(
            "POST",
            "domain-types/host_config/actions/bulk-update/invoke",
            json_data=json_data,
        )
        return self._handle_response(response)

    def bulk_delete_hosts(self, hostnames: list[str]) -> dict:
        json_data = {"entries": hostnames}

        response = self._make_request(
            "POST",
            "domain-types/host_config/actions/bulk-delete/invoke",
            json_data=json_data,
        )
        return self._handle_response(response)

    def get_host_etag(self, hostname: str) -> str:
        response = self._make_request(
            "GET",
            f"objects/host_config/{hostname}",
            params={"effective_attributes": False},
        )

        if response.status_code == 200:
            return response.headers.get("ETag", "*")
        else:
            raise CheckMKAPIError(f"Failed to get ETag for host {hostname}")
