"use client";

import {
  HelpCode,
  HelpExample,
  HelpSection,
  HelpWarning,
} from "../shared/step-help";

/** Built-in Help tab content for Send Webhook: every Configuration control with examples. */
export function SendWebhookHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Sends one HTTP request to a URL you choose, for example to tell
          another system which device changed. It works like a small Postman:
          method, URL, optional authentication, headers and body. It ends on{" "}
          <HelpCode>success</HelpCode> when every request answered 2xx,
          otherwise on <HelpCode>failure</HelpCode>. Nothing of the answer is
          available to later steps; the status and a short excerpt appear in the
          run view.
        </p>
      </HelpSection>

      <HelpSection title="url">
        <p>
          Must start with <HelpCode>http://</HelpCode> or{" "}
          <HelpCode>https://</HelpCode>. Use{" "}
          <HelpCode>{"{path.to.value}"}</HelpCode> placeholders after the host;
          values are URL-encoded. Placeholders in the scheme or host are
          refused. Redirects are not followed.
        </p>
        <HelpExample>
          {"https://hooks.example.com/notify?device={device.name}"}
        </HelpExample>
        <HelpWarning title="Allowed destinations">
          <p>
            Loopback, link-local and cloud-metadata addresses are refused;
            private network addresses are fine unless an administrator limited
            the destinations (<HelpCode>WEBHOOK_ALLOWED_TARGETS</HelpCode>), in
            which case anything else is refused. With a credential, https and a
            verified certificate are required outside development.
          </p>
        </HelpWarning>
      </HelpSection>

      <HelpSection title="method">
        <p>GET, POST, PUT, PATCH or DELETE. Default POST.</p>
      </HelpSection>

      <HelpSection title="auth_type and credential_reference">
        <p>
          <HelpCode>none</HelpCode> sends no credentials.{" "}
          <HelpCode>basic</HelpCode> uses a <HelpCode>generic</HelpCode>{" "}
          credential (username and password). <HelpCode>bearer</HelpCode> sends{" "}
          <HelpCode>Authorization: Bearer …</HelpCode> and{" "}
          <HelpCode>header</HelpCode> sends the token in the header named by{" "}
          <HelpCode>auth_header_name</HelpCode> (default{" "}
          <HelpCode>X-API-Key</HelpCode>); both use a <HelpCode>token</HelpCode>{" "}
          credential. Create credentials under Settings → Credentials; a secret
          is never typed into the step, and an SSH credential cannot be used
          here. An <HelpCode>Authorization</HelpCode> header cannot be typed
          into <HelpCode>headers</HelpCode>.
        </p>
      </HelpSection>

      <HelpSection title="headers">
        <p>
          Name and value pairs. Values accept placeholders and must be a single
          line. Host, Content-Length, Transfer-Encoding and Connection cannot be
          set, nor Authorization when authentication is on.
        </p>
        <HelpExample>
          {"X-Device: {device.name}\nX-Location: {nautobot.location.name}"}
        </HelpExample>
      </HelpSection>

      <HelpSection title="body_type and body">
        <p>
          <HelpCode>json</HelpCode> (default) sets Content-Type
          application/json; substituted values are JSON-escaped, so a name with
          a quote cannot break the body, and the result must be valid JSON.{" "}
          <HelpCode>form</HelpCode>: one <HelpCode>key=value</HelpCode> per
          line, values URL-encoded. <HelpCode>text</HelpCode> is sent as
          written. <HelpCode>none</HelpCode> sends no body (e.g. GET). Maximum
          256 KiB.
        </p>
        <HelpExample>
          {
            '{"device": "{device.name}", "ip": "{device.primary_ip4}", "count": {device_count}}'
          }
        </HelpExample>
        <p>
          Run-level placeholders: <HelpCode>{"{devices}"}</HelpCode>,{" "}
          <HelpCode>{"{device_count}"}</HelpCode> and{" "}
          <HelpCode>{"{run_summary}"}</HelpCode>.
        </p>
      </HelpSection>

      <HelpSection title="per_device">
        <p>
          Off (default): one request per run, device placeholders use the first
          device. On: one request per device, each with its own attributes, at
          most 50 per execution (more devices end the step on failure). Place
          the step after Fan In for one request per run when the workflow fans
          out.
        </p>
      </HelpSection>

      <HelpSection title="timeout_seconds and verify_ssl">
        <p>
          Wait 1–60 seconds for the answer (default 10).{" "}
          <HelpCode>verify_ssl</HelpCode> checks the server certificate;
          switching it off works in development only.
        </p>
      </HelpSection>
    </div>
  );
}
