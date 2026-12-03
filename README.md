# [MeshMap.net](https://meshmap.net/)
A nearly live map of [Meshtastic](https://meshtastic.org/) nodes seen by the official Meshtastic MQTT server, with an optional overlay of public [MeshCore](https://map.meshcore.io/) nodes.

## Features
- Shows all position-reporting nodes heard by Meshtastic's [Public MQTT Server](https://meshtastic.org/docs/software/integrations/mqtt/#public-mqtt-server)
  - Includes nodes self-reporting to MQTT or heard by another node reporting to MQTT
- Node data is updated every minute
- Nodes are removed from the map if their position is not updated after 8 hours
- Search for nodes by name or ID
- Optional MeshCore overlay from the public MeshCore map, with separate markers, counts, and layer toggles

## Docker Compose

Run the map and the MQTT observer on a Linux host:

```bash
docker compose up -d --build
```

The map is published on port 8100. Set `MESHMAP_PORT` to choose another host port:

```bash
MESHMAP_PORT=8080 docker compose up -d --build
```

## MeshCore overlay

The Layers control (bottom left of the map) shows Meshtastic nodes, MeshCore nodes, or both. MeshCore roles can be filtered on their own: repeater (diamond), companion/client (circle), room server (square), and sensor (triangle). Clusters are teal rounded squares marked MC, so they stay distinct from the round Meshtastic clusters when zoomed out. Search matches MeshCore names and public keys as well as Meshtastic nodes.

`https://map.meshcore.io/api/v1/nodes` is public and needs no API key. Two things keep it off the browser path: the response is about 60 MB, and `Access-Control-Allow-Origin` is only `https://map.meshcore.dev`. A small host-side fetcher downloads it, drops nodes last heard more than 90 days ago (change that with `--max-age-days`, or pass `0` to keep every published node), and atomically writes a slim `website/meshcore_nodes.json`. nginx serves that file same-origin, the same way it serves `nodes.json` from meshobserv.

```bash
python3 scripts/fetch-meshcore-nodes.py -o website/meshcore_nodes.json
# refresh about every 10 minutes:
./scripts/run-meshcore-fetch.sh /path/to/website/meshcore_nodes.json
```

Point `-o` at the directory nginx serves. The script uses only the Python 3 standard library. On a host without Python:

```bash
docker run --rm -v /data/meshmap.net:/work -w /work python:3-alpine \
  python3 scripts/fetch-meshcore-nodes.py -o website/meshcore_nodes.json
```

`MESHCORE_FETCH_INTERVAL` (seconds, default 600) and `MESHCORE_MAX_AGE_DAYS` (default 90) configure the loop. Each run re-downloads the upstream feed (it does not send ETag / Last-Modified), so raise the interval if you want less traffic. The page revalidates the slim file every couple of minutes. Turn on nginx gzip for JSON if it is not already (`gzip_types application/json;`). A failed fetch leaves the previous file in place.

The map still works with only Meshtastic data. Until the fetcher has been run, the Layers control reports that MeshCore data is unavailable.

## FAQs

### How do I get my node on the map?
These are general requirements. Refer to the [official docs](https://meshtastic.org/docs/) or reach out to the fantastic [Meshtastic](https://meshtastic.org/) community for additional support.
- First, make sure you are running a [recent firmware](https://meshtastic.org/downloads/) version
- Use the default primary channel and encryption key
- Enable "OK to MQTT" in LoRa configuration, signaling you want your messages uplinked via MQTT
- Enable position reports from your node
  - This may mean enabling your node's built-in GPS, sharing your phone's location via the app, or setting a fixed position
  - Ensure "Position enabled" is enabled on the primary channel
  - Ensure "Precise location" is disabled on the primary channel and the configured precision is between 23.3 km (14.5 miles) and 364 m (1194 ft), inclusive
    - See [Restrictions on the Public MQTT Server](https://meshtastic.org/docs/software/integrations/mqtt/#restrictions-on-the-public-mqtt-server) for details

If your node can be heard by another node already reporting to MQTT, that's it!

#### To enable MQTT reporting
- Enable the MQTT module, using all default settings, possibly with a custom root topic
  - View nodes around your area on the map to find MQTT topics being used
- Configure your node to connect to wifi or otherwise connect to the internet
- Enable MQTT uplink on your primary channel
  - It is not necessary, and not recommended unless you know what you're doing, to enable MQTT downlink

Note: The "Map reporting" option in the MQTT configuration reports [additional data](https://meshtastic.org/docs/configuration/module/mqtt/#map-reporting-enabled) about your node only. It does not report other nodes heard over LoRa.

### Does the map allow manual/self-reported nodes (not over MQTT)?
No, and that's a feature. The goal of this map is to provide a reasonably up-to-date, reliable data source for node locations.

### What do the lines drawn between nodes represent?
When a node is selected, lines may appear between it and nearby nodes.
These lines indicate communication between nodes over LoRa, but not necessarily a direct connection.
Nodes reporting to MQTT are shown to be communicating with the nodes they report, but the path (hops) is unknown.
[Neighbor Info](https://meshtastic.org/docs/configuration/module/neighbor-info/) reports are parsed to show connections between neighbors.

### Can you add this awesome new feature I just came up with? (Or you'd like to report a bug)
Maybe! Open a GitHub issue and let's discuss it. Pull requests welcome!

### How do MeshCore nodes get on the map?
They are copied from the public [MeshCore map](https://map.meshcore.io/), not from this host's MQTT feed. Run the fetcher in the MeshCore overlay section above. The overlay shows the name, role, public key, radio settings, and last advertisement that map already publishes. This project does not add a way to submit nodes, and it does not need an API key.

### Can I use your code for my own map?
Sure! But please pay attention to the license so we can all benefit from your improvements. :)
