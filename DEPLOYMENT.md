# Deploying Sifra — free subdomain and your own domain

Sifra is a Streamlit app, so it can be deployed in two ways:

| Option | Cost | Best for | Custom domain | Multi-GB recordings |
|---|---|---|---|---|
| **Oracle Cloud Always Free VM + Docker + Caddy** (recommended) | Free (card verification required) | Full app, FFmpeg, large inbox files, long transcription jobs | Yes — DuckDNS free subdomain or your own domain | Yes — use the server inbox |
| **Streamlit Community Cloud** | Free | Quick demo / small classes | Free `*.streamlit.app` address only | Not recommended — free apps have tight resource limits |
| **Home/office PC + Cloudflare Tunnel** | Free tunnel; domain cost only | A machine you can leave switched on | Yes — any domain on Cloudflare | Yes — bounded by your disk/upload speed |
| **Hugging Face Spaces Docker** | Paid plan for new Docker Spaces in 2026 | Paid demos | Paid/custom-domain options | Depends on persistent storage |

> **Quick answer:** Use **Oracle Cloud Always Free** (Ampere A1, Ubuntu, Docker) and put **Caddy** in front for automatic HTTPS. Use **DuckDNS** for a free `*.duckdns.org` name, or point **`sifra.ir-ideate.com`** (or another domain you own) at the VM. That gives you your own domain, TLS, and enough disk/CPU for 3-hour recordings without paying for hosting.

---

## 1. Prepare the application

On your computer (or directly on the server):

```bash
# Push to GitHub, or copy the project folder to the server with scp/rsync.
# Create the env file from the example and add 5+ Gemini keys.
cp .env.example .env
nano .env
```

In `.env`, the simplest way to rotate 5 keys is one line:

```dotenv
GEMINI_API_KEYS=AIza...key1,AIza...key2,AIza...key3,AIza...key4,AIza...key5
```

Numbered keys also work:

```dotenv
GEMINI_API_KEY_1=AIza...key1
GEMINI_API_KEY_2=AIza...key2
GEMINI_API_KEY_3=AIza...key3
GEMINI_API_KEY_4=AIza...key4
GEMINI_API_KEY_5=AIza...key5
```

Every Gemini call checks keys out round-robin. A key that hits a quota/rate limit is benched for its cooldown and the operation moves to the next key; parallel sections and transcription chunks all share the same pool, so bulk jobs do not stampede one key. Configure at least 5 keys for heavy use, and check each key belongs to the intended Google project/account and has the Generative Language API enabled.

Create the inbox folder (used for multi-GB recordings):

```bash
mkdir -p data/sifra_inbox data/sifra_cache
```

Test locally first:

```bash
docker build -t sifra .
docker compose up -d
# local test: http://localhost:8501
```

---

## 2. Recommended host: Oracle Cloud Always Free VM

Oracle's Always Free tier gives a home-region VM with (per Oracle's Always Free documentation in 2026):

- **Ampere A1 flex:** 1,500 OCPU-hours and 9,000 GB-hours/month — for Always Free tenancies this is equivalent to **2 OCPUs and 12 GB RAM total** (older accounts/trials may see different allocations).
- **AMD micro:** 2 × `VM.Standard.E2.1.Micro` (1 GB RAM each) — too small for video work.
- **Storage:** 200 GB total block/boot volume.
- **Outbound transfer:** 10 TB/month.
- Always Free instances can be reclaimed if they stay very idle for 7 days; open the app or monitor it occasionally, or use a paid/upgraded account if you need an SLA.

### 2.1 Create the VM

1. Sign up at <https://www.oracle.com/cloud/free/> and choose the **home region closest to your users** (for India, Mumbai/Hyderabad if available).
2. Console → **Compute → Instances → Create instance**.
3. Image: **Ubuntu 24.04** (Always Free eligible).
4. Shape: **VM.Standard.A1.Flex**, **2 OCPUs / 12 GB RAM** if available. If you get "out of host capacity", try another availability domain or retry later; do not switch to a paid shape unless you accept the cost.
5. Boot volume: 100–200 GB (your total free storage allowance is 200 GB). Leave the public IPv4 address assigned; save the SSH private key.
6. After creation, note the **public IPv4 address**.

### 2.2 Open only the needed ports

In the instance's VCN → **Security Lists / Network Security Groups**, add ingress rules from `0.0.0.0/0`:

- TCP **80** (Let's Encrypt HTTP challenge + redirect)
- TCP **443** (HTTPS)
- TCP **22** only from your own IP if possible

Do **not** expose port 8501 publicly. Docker Compose binds it to `127.0.0.1`, and Caddy proxies it.

### 2.3 Install Docker and deploy

SSH in (Ubuntu user is usually `ubuntu`):

```bash
ssh -i path/to/private-key ubuntu@YOUR_VM_PUBLIC_IP

# Install Docker Engine + Compose plugin
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
newgrp docker
docker --version && docker compose version

# Put the Sifra project in /opt/sifra (git clone or scp/rsync from your machine)
sudo mkdir -p /opt/sifra
sudo chown "$USER":"$USER" /opt/sifra
cd /opt/sifra
git clone <YOUR_REPO_URL> .        # or copy files here with scp/rsync

# Configure secrets and folders
cp .env.example .env
nano .env                          # add GEMINI_API_KEYS=... (or numbered keys)
mkdir -p data/sifra_inbox data/sifra_cache

docker compose up -d --build
docker compose logs -f --tail=100
```

Open `http://YOUR_VM_PUBLIC_IP:8501` only if you temporarily allow port 8501 from your IP; normally continue to DNS + Caddy and test through `https://`.

### 2.4 Install Caddy (automatic HTTPS)

On Ubuntu:

```bash
sudo apt update
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
  | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

Copy `Caddyfile.example` to `/etc/caddy/Caddyfile` and replace `sifra.example.com` with your actual hostname:

```bash
sudo cp Caddyfile.example /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
```

Caddy listens on 80/443, proxies to `127.0.0.1:8501`, and obtains/renews a free Let's Encrypt certificate once DNS points at the VM.

Useful checks:

```bash
curl -I http://YOUR_DOMAIN
curl -I https://YOUR_DOMAIN
sudo journalctl -u caddy -n 80 --no-pager
docker compose logs --tail=80
```

---

## 3. Free domain option: DuckDNS (`your-name.duckdns.org`)

DuckDNS is the most reliable free subdomain for a self-hosted app: free dynamic DNS, supports A/AAAA records, and works with Caddy/Let's Encrypt.

1. Go to <https://www.duckdns.org/> and sign in.
2. Create a subdomain, for example `sifra-ir-ideate`, giving `sifra-ir-ideate.duckdns.org`.
3. Set its **current IP** to your Oracle VM's public IPv4 address.
4. Click **update ip**; verify with `nslookup sifra-ir-ideate.duckdns.org` or `dig +short`.
5. Put `sifra-ir-ideate.duckdns.org` in `/etc/caddy/Caddyfile` and reload Caddy.

If your VM's public IP can change (ephemeral IP after stop/start), keep DuckDNS updated from the VM using the token shown on the DuckDNS page:

```cron
*/10 * * * * curl -fsS "https://www.duckdns.org/update?domains=sifra-ir-ideate&token=YOUR_DUCKDNS_TOKEN&ip=" >/dev/null
```

Other free names:

- **`yourname.is-a.dev`** — free developer subdomain via a GitHub pull request; check its current record requirements before applying.
- **`yourname.eu.org`** — free domain/subdomain, but manual approval can take a long time.
- **`YOUR_IP.sslip.io` or `YOUR_IP.nip.io`** — instant DNS for testing only (no signup), not brandable.
- Avoid old free `.tk/.ml/.ga` registrars: availability and reliability are not dependable.

---

## 4. Your own domain (recommended: `sifra.ir-ideate.com`)

If you already own `ir-ideate.com`, use a **subdomain** for Sifra so the existing company website stays untouched.

### 4.1 Buy or reuse a domain

- **Cloudflare Registrar** (<https://www.cloudflare.com/products/registrar/>) sells domains at registry/ICANN cost with free DNS, DNSSEC and WHOIS privacy. `ir-ideate.com` may already be managed there or elsewhere.
- Any registrar works (Namecheap, Porkbun, GoDaddy, BigRock, etc.). You only need access to its DNS records.

### 4.2 Point DNS at the VM

**Cloudflare DNS (recommended):**

1. Add the domain to Cloudflare (change nameservers at your registrar to the two Cloudflare nameservers if not already done).
2. DNS → Records → Add record:
   - Type **A**, Name **`sifra`**, IPv4 **YOUR_VM_PUBLIC_IP**, Proxy status **DNS only** (grey cloud).
   - Optional: Type **A**, Name **`@`**, same IP (if you want the root domain to open Sifra).
   - Optional: Type **CNAME**, Name **`www`**, Target **`sifra.ir-ideate.com`** (or your root), DNS only.
3. Wait a minute, then verify: `dig +short sifra.ir-ideate.com` returns your VM IP.
4. In `/etc/caddy/Caddyfile` use:

```caddyfile
sifra.ir-ideate.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8501 {
        flush_interval -1
    }
}
```

5. Reload Caddy. It will obtain HTTPS for `sifra.ir-ideate.com` automatically.

**Other registrars (GoDaddy, Namecheap, etc.):** create the same **A** record `sifra` → `YOUR_VM_PUBLIC_IP` (and optional `www` CNAME). If you want Cloudflare's proxy/CDN, first get HTTPS working with DNS-only; if you later turn on the orange cloud, use a Cloudflare Origin Certificate or Caddy's DNS challenge instead of relying on HTTP-01. Note that Cloudflare's free proxied plan limits request bodies (about 100 MB), so keep the record **DNS only** if you want large browser uploads; the server inbox bypasses the browser upload path.

If your VM public IP changes, update the A record (or use DuckDNS dynamic DNS for a free name). On Oracle, avoid releasing the instance/ephemeral IP; a paid reserved public IP is optional.

---

## 5. Zero-cost alternative: Streamlit Community Cloud

Good for a quick demo with small files, not for multi-GB 3-hour videos.

1. Push the project to a GitHub repository (private or public).
2. Go to <https://share.streamlit.io/> → **Create app** → **Deploy a public app from GitHub** (or deploy from an existing repo).
3. Select repository, branch and entry point `app.py`; choose Python **3.12**; click **Deploy**.
4. App → **Settings → Secrets**: paste your secrets in TOML form:

```toml
GEMINI_API_KEYS = ["AIza...key1", "AIza...key2", "AIza...key3", "AIza...key4", "AIza...key5"]
GEMINI_MODELS = "gemini-3.6-flash,gemini-3.5-flash"
```

5. The free address is `https://<your-app>.streamlit.app`.
6. Limitations: free resource quotas, app sleeps after inactivity, browser uploads are limited by platform/proxy resources, and there is no free bring-your-own-domain flow. For your own domain **and** reliable 3-hour uploads, use the VM + Caddy track above.

---

## 6. Alternative: run on your own PC with Cloudflare Tunnel

Use this if you have a capable always-on Windows/Linux PC and own a domain managed by Cloudflare.

1. Run Sifra locally (`streamlit run app.py` or Docker Compose) on port 8501.
2. Install `cloudflared` from Cloudflare's downloads page.
3. Authenticate and create a tunnel:

```bash
cloudflared tunnel login
cloudflared tunnel create sifra
cloudflared tunnel route dns sifra sifra.ir-ideate.com
```

4. Create `config.yml`:

```yaml
tunnel: <TUNNEL_ID>
credentials-file: C:\Users\YOUR_USER\.cloudflared\<TUNNEL_ID>.json
ingress:
  - hostname: sifra.ir-ideate.com
    service: http://localhost:8501
  - service: http_status:404
```

5. Run `cloudflared tunnel --config config.yml run sifra`; install it as a Windows service/Linux systemd service so it starts on boot.
6. No router port forwarding or public IP is needed; HTTPS is handled by Cloudflare. The PC must stay on, and large uploads are limited by your home upload speed.

---

## 7. Largest uploads and worst-case 3-hour video

Sifra defaults:

- Browser/Streamlit limit and app media limit: **102,400 MB (100 GiB)**, configurable down with `MAX_AUDIO_MB` if you want tighter limits.
- `.streamlit/config.toml` has `server.maxUploadSize = 102400`.
- Any video is reduced with FFmpeg to **mono 16 kHz 32 kbps MP3** before transcription. A 3-hour lecture becomes roughly **43 MB of speech audio**, not a multi-GB upload.
- That speech MP3 is split into **4-minute chunks with a 2-second overlap**, transcribed in parallel (4 workers by default) and stitched in order. A 3-hour recording is about **45 chunks**; every chunk uses the rotating Gemini key pool and has its own timeout and retries.
- Give the server enough temporary disk for the original + converted audio, and keep the Gemini key pool stocked (5+ keys) for large batches.

### Multi-GB recordings: server inbox (recommended)

Streamlit buffers browser uploads in memory before the app receives them, so a 10–100 GB browser upload can exhaust RAM even though the app accepts it. For large files:

1. Ensure the inbox folder exists on the server: `data/sifra_inbox` (Docker Compose mounts it at `/data/sifra_inbox`).
2. Copy the recording directly to the server/mounted drive:

```bash
# from your PC
scp -i path/to/key "E:\lectures\physics-3hr.mp4" ubuntu@YOUR_VM_IP:/opt/sifra/data/sifra_inbox/
```

3. In Sifra → **Voice-to-Text**, the file appears under **Server inbox recording**. Click **Use inbox recording** and then **Transcribe**.
4. The file is processed in place on disk (no browser upload, no duplicated original in memory). Only the speech MP3 and chunks are written to temp storage.

For an attached Oracle block volume, mount it at e.g. `/data` and set in `.env`:

```dotenv
MEDIA_INBOX_DIR=/data/sifra_inbox
```

(If using Docker Compose, add a bind/volume mapping for that folder and update `MEDIA_INBOX_DIR` in `docker-compose.yml`.)

If you want the absolute lowest cost for transcription, this design already avoids uploading video to a paid AI service: local FFmpeg extracts only speech, and Gemini processes small 4-minute audio chunks on your rotated keys. For truly offline transcription you would replace Gemini transcription with a local Whisper server; Sifra's provider registry intentionally remains Gemini-only.

---

## 8. Protect the deployment

The app does not have a built-in login screen. On a public URL, protect it so only your school/team can use it and so saved library/transcripts are not public:

- **Caddy basic auth (quickest):**

```bash
caddy hash-password --plaintext 'choose-a-long-password'
```

Uncomment the `basic_auth` block in `/etc/caddy/Caddyfile`, paste the hash, and reload Caddy.

- **Cloudflare Zero Trust Access** (if the domain is on Cloudflare): create a self-hosted Access application for `sifra.ir-ideate.com` with email/Google login and allow only your team's emails.
- Keep `.env` and `.streamlit/secrets.toml` off Git, restrict SSH to your IP, and back up `data/sifra_cache` if you want to keep saved transcripts/library data.

### Troubleshooting reverse proxies

- **Streaming looks stuck / WebSockets disconnect:** Caddy proxies WebSockets automatically and `flush_interval -1` keeps chat streaming responsive. If using Nginx instead, set `proxy_http_version 1.1`, `proxy_set_header Upgrade $http_upgrade`, `proxy_set_header Connection "upgrade"`, `proxy_read_timeout 3600s`, and `client_max_body_size 0;`.
- **CORS/host errors behind a proxy:** add `enableCORS = false` under `[server]` in `.streamlit/config.toml` (or set `STREAMLIT_SERVER_ENABLE_CORS=false`) and reload/restart the container. Keep HTTPS on the public domain.
- **Caddy certificate fails:** confirm the DNS A record points to the VM (`dig +short YOUR_DOMAIN`), ports 80 and 443 are open in the Oracle security list, and no other process is listening on port 80. Check `sudo journalctl -u caddy -n 100 --no-pager`.

---

## 9. Post-deploy checklist

- [ ] `https://YOUR_DOMAIN` opens the Sifra landing page and **Open Sifra workspace** opens `?page=workspace`.
- [ ] Sidebar → **Providers** shows `5 Gemini keys active in rotation · all ready` (or your key count).
- [ ] Generate notes/summary/flashcards/quiz on a short test source; verify multiple keys show uses after heavy work.
- [ ] Voice-to-Text with a short video works; test the inbox with a larger file.
- [ ] `docker compose ps`, `docker compose logs`, Caddy logs are clean.
- [ ] URL is protected with basic auth or Cloudflare Access.
- [ ] `.env` has no keys committed to Git; `git status` is clean before pushing.
