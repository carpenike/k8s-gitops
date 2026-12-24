# mfp-connect

Lets invited people use the MyFitnessPal tools with their own account. They
link it themselves on a web page, `https://mfp.holthome.net/connect`
(`mfp.${SECRET_DOMAIN}`), with a small Chrome extension. It is the
homelab-mcp image in a mode that serves the `mfp_*` tools and nothing else.
How linking works, what protects each person and what does not:
`docs/MFP-CONNECT.md` in carpenike/mcp.

Manifests: `kubernetes/apps/mfp-connect/`.

**Public since 2026-12-24**, with Ryan's go-ahead. Signing in still takes
membership of the Pocket ID group `mfp-connect`. Inviting someone is a separate
decision each time ([below](#before-inviting-someone)).

## Pieces

| | |
| --- | --- |
| Server | Deployment `mfp-connect`, one replica, `Recreate`. Rate limits, request spacing and preview tokens are kept in the process, so never run two. |
| Route | `mfp.${SECRET_DOMAIN}` on `envoy-external` and `envoy-internal`, `native` ([gateway-auth.md](../platform/gateway-auth.md)): the server has its own Pocket ID client. The internet can reach it. |
| Database | CloudNativePG `mfp-connect-db`, one instance, 1Gi, **no backups**. Not `postgres17`, so this server has no route to the shared database and a login someone deletes does not stay in its backups. |
| Secrets | 1Password item `mfp-connect`, below. Nothing is shared with homelab-mcp, and neither server accepts the other's tokens. |
| Network | Default deny. In: both gateways on 9200. Out: Pocket ID, `www.` and `api.myfitnesspal.com`, and its own database. |

The namespace is separate from `homelab-mcp` because people outside the
household will sign in here.

## Before merging

1. In Pocket ID, create a group `mfp-connect` and add only Ryan. Use it for
   nothing else.
2. In Pocket ID, create a client:
   - Name `mfp-connect`, confidential (public client off), PKCE on.
   - Callback URLs `https://mfp.holthome.net/oauth/callback` and
     `https://mfp.holthome.net/connect/callback`.
   - Allowed groups: `mfp-connect` only.
3. Create the 1Password item. This asks for the client id and secret,
   generates the rest, and prints no values:

   ```sh
   (
     set -eu; umask 077
     t="$(mktemp)"; trap 'rm -f "$t"' EXIT
     printf 'Pocket ID client id: '; read -r CID
     printf 'Pocket ID client secret (hidden): '; read -rs CSEC; echo
     export CID CSEC
     export DBP="$(openssl rand -hex 32)" KEY="$(openssl rand -base64 32)"
     export PEM="$(openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 2>/dev/null)"
     jq -n 'def f(n; v): {id: n, label: n, type: "CONCEALED", value: v};
       {title: "mfp-connect", category: "SECURE_NOTE", fields: [
         f("pocketid_client_id"; env.CID), f("pocketid_client_secret"; env.CSEC),
         f("db_password"; env.DBP), f("login_key"; env.KEY),
         f("oauth_signing_key"; env.PEM)]}' > "$t"
     op item create --vault k8s-secrets --template "$t" > /dev/null
     echo created
   )
   ```

Merged without the item, the Kustomization stays unready and nothing else is
affected. Once the item exists, force-sync both ExternalSecrets
([external-secrets.md](../platform/external-secrets.md)).

## Testing at home

1. Build the extension from carpenike/mcp:
   `python3 mfp-connect-extension/build.py https://mfp.holthome.net out/`.
   In desktop Chrome, open `chrome://extensions`, turn on Developer mode and
   load `out/extension`.
2. Open `https://mfp.holthome.net/connect`, sign in, agree, and connect.
3. claude.ai connectors call from Anthropic's servers, so they cannot reach a
   home-only address. Test with Claude Code on a computer at home:

   ```sh
   claude mcp add --transport http mfp-test https://mfp.holthome.net/mcp
   ```

   Then `/mcp` in Claude Code signs in.
4. Read a day, log one entry, and delete it. Check that the diary matches in
   the MyFitnessPal app.
5. Click **Disconnect** on the page. The tools should then say no account is
   linked.

Passed on 2026-12-24: MyFitnessPal accepted reads, a log and a delete with
only the session cookies the extension sends.

## Before inviting someone

- Every invited person gets a Pocket ID account, and the gateway login has no
  group check. Limit each public app that signs people up by itself to a Pocket
  ID group first, then give the new account only the `mfp-connect` group.
- The extension is not in the Chrome Web Store yet. Until it is, the page says
  to add the copy they were given. The server already uses the Store's id, so
  once Google approves the listing, set
  `HOMELAB_MCP_MFP_CONNECT_EXTENSION_IN_STORE` to `"true"`.
- Cloudflare challenges some automated clients on this name (seen on
  2026-12-24 with a Python client). Claude's servers may be one of them when
  someone adds the connector, so the name needs an exception there.
- Checked on 2026-12-24: the home test above, and a security review of the
  server. The review led to trusting only the pod network for
  `X-Forwarded-For`, so a caller can't get around the rate limits.

## Removing someone, and turning it off

Take the person out of the Pocket ID group, then:

```sh
kubectl -n mfp-connect exec deploy/mfp-connect -- homelab-mfp-people list
kubectl -n mfp-connect exec deploy/mfp-connect -- homelab-mfp-people remove <sub>
```

The second command is what cuts off access at once. To turn everything off,
scale the Deployment to 0 or remove `kubernetes/apps/mfp-connect`; removing it
also deletes the database and every stored login.

## Updates

The image is pinned by hand to a carpenike/mcp commit and digest, separately
from homelab-mcp's pin. A fix to the `mfp_*` tools needs both bumped.
