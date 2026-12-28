# Homelab, NAS & 3-Drive Docker Guide

## 1. Windows NAS Drive Mapping

Inside **Settings... → Map Network Share / Linux Mount...**:
1. Enter your NAS share (`\\192.168.1.50\Anime` or `smb://nas/Anime`).
2. Pick a Windows drive letter (`Z:`, `Y:`, etc.) and optional SMB credentials (passwords are never saved to `config.json`).
3. Click **Map Windows Drive Now** to execute `net use` cleanly.

### Samba `._*` Veto Note
Many Samba/NAS configs include `veto files = /._*/.DS_Store/` to block macOS AppleDouble files. AnimeMKV Studio writes temporary mux files using the **`_animemkv_tmp_`** prefix (no leading `._`) before renaming atomically, preventing `open file error` on NAS shares.

---

## 2. Linux & 3-Drive Docker Deployment

AnimeMKV Studio's core engines (`makemkv_backend.py`, `mkvmerge_backend.py`, `metadata_backend.py`, `network_helper.py`) are pure Python, making it easy to run on a dedicated multi-drive Linux ripping box inside a GUI container (`Xvfb` + `noVNC`) — accessible from any desktop or phone browser.

### Step 1: Avoid `CAP_SYS_ADMIN` Inside Docker
Mounting SMB shares *inside* a Docker container requires elevated `SYS_ADMIN` privileges. Instead, use the **Map Network Share / Linux Mount...** dialog to generate clean host/compose CIFS snippets:

```yaml
volumes:
  anime_tv:
    driver: local
    driver_opts:
      type: cifs
      o: "username=YOUR_USER,password=YOUR_PASSWORD,vers=3.0,uid=1000,gid=1000,file_mode=0664,dir_mode=0775,iocharset=utf8"
      device: "//192.168.1.50/Anime"
```

Or mount on the Linux host via `/etc/fstab` and bind-mount `/mnt/anime:/media/anime`.

### Step 1b: File Ownership & Permissions (`PUID`, `PGID`, `UMASK`)
The RipDeck container drops from `root` to `PUID:PGID` (using `gosu`) and applies `UMASK` automatically so ripped MKVs and folders are writable/deletable by your host and NAS users while retaining optical drive (`/dev/sr*`, `/dev/sg*`) and GPU (`/dev/dri/*`) device access:

- **Linux desktop/server (default):** `PUID=1000`, `PGID=1000`, `UMASK=002` (check your host user with `id`).
- **unRAID (`nobody:users`):** `PUID=99`, `PGID=100`, `UMASK=000` (dirs `777`, files `666`) or `UMASK=002` (dirs `775`, files `664`).
- **Use plain literal values in `.env`:** Write `PUID=99`, `PGID=100`, `UMASK=000` — do not paste Docker Compose `${PUID:-...}` interpolation syntax into `.env`.
- **Verify write access as the non-root runtime user:** Pass `-u <PUID>:<PGID>` when testing mounts (e.g. `docker exec -u 99:100 ripdeck sh -c 'touch /media/movies/.write_test && rm /media/movies/.write_test'`); plain `docker exec` runs as `root` and can mask non-root permission errors.

### Step 1c: Host NFS, SELinux & Boot Ordering Notes
- **fstab options:** Add `,nofail` to `/etc/fstab` NFS entries so the host boots cleanly if the NAS is offline, and avoid `x-systemd.automount` on Docker-mounted shares (Docker can bind-mount the empty local stub before automount triggers).
- **Wait for NFS before starting Docker:** Add a `docker.service` systemd drop-in (`/etc/systemd/system/docker.service.d/wait-nfs.conf`) with `[Unit]`, `After=remote-fs.target`, and `Wants=remote-fs.target`, then run `sudo systemctl daemon-reload`.
- **SELinux-enforcing hosts:** If `getenforce` returns `Enforcing`, run `sudo setsebool -P container_use_nfs 1` so containers can read and write NFS bind mounts across reboots.
- **Stale file handle (`ESTALE`) recovery & prevention:** If an NFS/SMB share drops or remounts on the host while RipDeck is running, the container may hit `Stale file handle` (`ESTALE`). Remount on the host (`sudo umount -l <host-mount> && sudo mount -a`) and recreate the container (`docker compose up -d --force-recreate ripdeck`). On Linux hosts with shared mount propagation, append `:rslave` to host NFS/SMB bind mounts (e.g. `${HOST_ANIME_DIR}:/media/anime:rslave`) so host remounts propagate into the running container without going stale.

### Step 2: Identify Both `/dev/srX` and `/dev/sgX` for MakeMKV
MakeMKV requires **both** the optical block device (`/dev/sr*`) and its paired SCSI generic device (`/dev/sg*`). Run on the Linux host:

```bash
lsscsi -g
```

### Step 3: Example `docker-compose.yml` for a 3-Drive Ripping Box

```yaml
services:
  animemkv-studio:
    image: animemkv-studio:latest
    container_name: animemkv-studio
    restart: unless-stopped
    ports:
      - "5800:5800"
    devices:
      - /dev/sr0:/dev/sr0
      - /dev/sg0:/dev/sg0
      - /dev/sr1:/dev/sr1
      - /dev/sg1:/dev/sg1
      - /dev/sr2:/dev/sr2
      - /dev/sg2:/dev/sg2
    volumes:
      - /fast-ssd/animemkv-staging:/app/staging
      - /opt/animemkv-config:/app/config
      - anime_tv:/media/anime
      - movies:/media/movies
```

- Point **Local Staging Folder** to the fast local SSD (`/app/staging`).
- Point **Default Anime TV Root** and **Default Movie Root** to `/media/anime` and `/media/movies` — `mkvmerge` will write finished splits straight to your NAS without filling up the container's local disk.
