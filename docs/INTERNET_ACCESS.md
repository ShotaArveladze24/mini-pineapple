# Reaching Mini Pineapple from the internet

On the Pi, the app listens on `http://<pi-address>:8000`. That address only works on your home Wi-Fi.
**The Telegram bot already works from anywhere.** It connects out to Telegram, so you need nothing extra for it.
This guide is only about opening the **website** from outside your home.

> ⚠️ This site holds baby photos, health data and identity documents. Never "open a port" on your router and
> expose port 8000 directly. Use one of the options below: they give you HTTPS and don't reveal your home IP address.

## Which option?

| | Who can open it | Needs a domain | Cost | Effort |
|---|---|---|---|---|
| **A. Tailscale** (private network) | Only devices you add (your phone, partner's phone, laptop) | No | Free | ⭐ easiest |
| **B. Tailscale Funnel** | Anyone with the link (then your password) | No (`…ts.net` address) | Free | ⭐ easy |
| **C. Cloudflare Tunnel + Access** | Anyone you allow by e-mail, from any browser | Yes (~10 CHF/year) | Free plan | ⭐⭐ medium |

**Recommendation:**
- Only you and your partner? Use **A**. Nothing is public, so it's the safest option.
- Grandparents or others in a normal browser, without installing anything? Use **C**. Your own address (e.g. `https://baby.yourname.ch`) plus an e-mail check before the password.

---

## A. Tailscale: private access, nothing public

Tailscale builds a private, encrypted network between your devices. The Pi gets an address that only your devices can reach.

1. Create a free account at <https://tailscale.com> (sign in with Google, Microsoft or Apple).
2. On the Pi:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   ```
   Open the link it prints and approve the Pi.
3. Install the **Tailscale app** on your phone(s) and laptop and sign in with the same account.
4. Open **`http://raspberrypi:8000`**, using the Pi's name as shown in the Tailscale app. It works from anywhere: 4G, the office, abroad.

Optional: get HTTPS and a nicer address that is still private:
```bash
sudo tailscale serve --bg 8000
```
The site is then at `https://raspberrypi.<your-tailnet>.ts.net`. Put that address in `PUBLIC_URL` in `.env`.
Set `COOKIE_SECURE=true` only if you always use this HTTPS address.

## B. Tailscale Funnel: a public link without buying a domain

Do steps 1–2 of option A, then:
```bash
sudo tailscale funnel --bg 8000
```
The command prints a public address such as `https://raspberrypi.tail1234.ts.net` that anyone can open.
The app's password is now the only protection, so:
- set a **long `APP_PASSWORD`** (at least 16 characters; a passphrase is fine)
- set `COOKIE_SECURE=true` and `PUBLIC_URL=https://raspberrypi.tail1234.ts.net` in `.env`
- run `sudo systemctl restart mini-pineapple`

To turn it off: `sudo tailscale funnel --bg off` (or `sudo tailscale funnel reset`).

## C. Cloudflare Tunnel + Cloudflare Access: your own address, protected by e-mail

The Pi opens an outgoing, encrypted tunnel to Cloudflare. Cloudflare serves `https://baby.yourdomain.ch` and forwards
visitors through the tunnel. No router changes are needed, and it works even if your ISP blocks incoming connections.

### 1. Get a domain on Cloudflare
- Create a free account at <https://dash.cloudflare.com>.
- Buy a domain there (*Domain Registration → Register Domains*), or move an existing domain's nameservers to Cloudflare.

### 2. Create the tunnel (in the browser)
1. In the Cloudflare dashboard open **Zero Trust → Networks → Tunnels → Create a tunnel**.
2. Choose **Cloudflared**, name it `mini-pineapple`, and click **Save**.
3. Choose **Debian** and **arm64-bit**. Cloudflare shows two commands: one installs `cloudflared`, the other installs the service with a long token. Run both on the Pi. The second one looks like:
   ```bash
   sudo cloudflared service install eyJhIjoi...   # your token
   ```
4. Back in the dashboard, under **Public Hostname**, add:
   - Subdomain `baby`, domain `yourdomain.ch`
   - Service type **HTTP**, URL **`localhost:8000`**
5. Save. After a minute, `https://baby.yourdomain.ch` shows the login page.

### 3. Add an e-mail check in front of the site (strongly recommended)
1. **Zero Trust → Access → Applications → Add an application → Self-hosted.**
2. Application domain: `baby.yourdomain.ch`.
3. Add a policy: **Action Allow**, **Include → Emails** and list the addresses allowed in (yours, your partner's, the grandparents').
4. Keep the default **One-time PIN** login method.

Visitors now enter their e-mail address, receive a 6-digit code, and only then see the app's own login. The free plan allows up to 50 users.

### 4. Tell the app it's on HTTPS
In `.env` on the Pi:
```ini
PUBLIC_URL=https://baby.yourdomain.ch
COOKIE_SECURE=true
APP_PASSWORD=a-long-passphrase-only-you-know
```
Then run `sudo systemctl restart mini-pineapple`.

### Quick test without a domain
```bash
cloudflared tunnel --url http://localhost:8000
```
This prints a temporary random `https://….trycloudflare.com` address. It's good for trying things out, but it changes on every run and has no e-mail protection, so stop it with Ctrl+C afterwards.

---

## What the app already does to protect itself
- Every page requires the password (`APP_PASSWORD`). After 5 wrong attempts from the same address, logins are blocked for 15 minutes.
- Session cookies are `SameSite=Lax`, and `Secure` when `COOKIE_SECURE=true`. Security headers are sent: no framing, no MIME sniffing, HSTS on HTTPS.
- Photos, documents and the database stay on the Pi. Cloudflare and Tailscale only carry the encrypted traffic.

## Checklist before going public
- [ ] `APP_PASSWORD` is long and unique (not `change-me`)
- [ ] `COOKIE_SECURE=true` and `PUBLIC_URL` set, service restarted
- [ ] Option C: Cloudflare Access policy lists only your family's e-mails
- [ ] Backups run (`deploy/backup.sh` in cron) and are copied off the Pi
- [ ] Raspberry Pi OS kept up to date: `sudo apt update && sudo apt full-upgrade`
