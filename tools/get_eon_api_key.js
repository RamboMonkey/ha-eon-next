// Shows your E.ON Next API key (sk_live_...), for the Home Assistant E.ON Next integration.
// Run it in the browser console on https://www.eonnext.com while signed in to your account.
// It only talks to E.ON Next's own API and shows the key to you; it sends it nowhere else.
(async () => {
  const API = "https://api.eonnext-kraken.energy/v1/graphql/";
  const tokens = [];
  for (const k of Object.keys(localStorage)) {
    if (!k.startsWith("@@auth0spajs@@")) continue;
    try {
      const v = JSON.parse(localStorage.getItem(k));
      const b = v.body || v;
      if (b.id_token) tokens.push(b.id_token);
      if (b.access_token) tokens.push(b.access_token);
    } catch (e) {}
  }
  if (!tokens.length) {
    alert("Couldn't find your sign-in. Sign in at www.eonnext.com in this tab, open your account page, then run this again.");
    return;
  }
  const gql = async (token, query) => {
    const r = await fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify({ query }),
    });
    return r.json();
  };
  let token = null, existing = null, lastError = null;
  for (const t of tokens) {
    const r = await gql(t, "query { viewer { liveSecretKey } }");
    if (r.data && r.data.viewer) { token = t; existing = r.data.viewer.liveSecretKey; break; }
    lastError = r.errors;
  }
  if (!token) {
    console.error("E.ON Next refused the request:", JSON.stringify(lastError));
    alert("E.ON Next refused the request. See the console for details.");
    return;
  }
  let key = existing;
  if (!key) {
    if (!confirm("You don't have an API key yet. Create one now?")) return;
    const r = await gql(token, "mutation { regenerateSecretKey { key } }");
    key = r.data && r.data.regenerateSecretKey && r.data.regenerateSecretKey.key;
    if (!key) {
      console.error("Couldn't create a key:", JSON.stringify(r.errors));
      alert("Couldn't create a key. See the console for details.");
      return;
    }
  }
  prompt("Your E.ON Next API key. Copy it (Ctrl+C) and paste it into Home Assistant:", key);
})();
