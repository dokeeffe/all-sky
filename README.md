# All-sky camera

A Python service for repeatedly capturing images from an INDI-controlled
all-sky camera. It saves timestamped FITS and JPEG files, detects approximate
point sources, and provides a local web dashboard for the live image, source
annotations, star-count history, and manually generated timelapses.

![All-sky test image with detected sources marked](docs/images/allsky-test-sample.jpg)

*The regression-test FITS image converted to JPEG and annotated by the
application's source detector. It includes observatory structures as well as
about 50 detected sources.*

## Features

- Captures from an INDI camera and saves FITS and JPEG formats independently.
- Shows the latest image and an optional annotated preview in the dashboard.
- Records source counts in SQLite and charts the last six hours.
- Supports an optional roof-safety script and periodic S3-compatible uploads.
- Generates an MP4 timelapse on demand from saved JPEGs.
- Runs as a systemd user service or directly from the command line.

## Requirements

- Linux and Python 3.11 or newer.
- [`uv`](https://docs.astral.sh/uv/) for installing and running the Python app.
- `indiserver` and the INDI driver for your camera, installed by your system
  package manager.
- Camera device permissions for the account running the service.
- `ffmpeg` on `PATH` only if you want to generate timelapses.

The service starts its own camera INDI server. Its default port is **7625**;
port **7624** is reserved for the observatory INDI server and cannot be
selected for the camera server. Keep the two servers separate. The same
physical camera cannot be controlled concurrently by both servers.

## Install as a systemd user service

Run the installer from this repository as the Linux account that will access
the camera:

```sh
./install.sh
```

The installer synchronizes the production Python dependencies, creates
settings if they do not exist, and enables and starts
`allsky-camera.service`. It requires `uv` and `indiserver` to already be
installed. Install the camera's INDI driver separately.

To start user services at boot even when the account is not logged in:

```sh
sudo loginctl enable-linger "$USER"
```

Useful service commands:

```sh
systemctl --user status allsky-camera
systemctl --user restart allsky-camera
journalctl --user -u allsky-camera -f
```

The dashboard listens on `127.0.0.1:8080` by default. Open
<http://127.0.0.1:8080> on the observatory computer. The dashboard has no
authentication and includes camera settings; do not expose it directly to an
untrusted network. For remote access, use an authenticated, trusted reverse
proxy.

## Run manually

From the repository directory:

```sh
uv sync
uv run python -m allsky_app
```

The same options are available through the `allsky-camera` command:

```sh
uv run allsky-camera --help
```

By default, the application reads
`~/.config/allsky-camera/settings.json`, stores its database and temporary
files in `~/.local/state/allsky-camera/`, and saves camera images under
`~/Pictures/allsky/`. These paths can be changed through command-line options
or the dashboard's **Camera settings** panel:

```sh
uv run python -m allsky_app \
  --config ~/.config/allsky-camera/settings.json \
  --state-dir ~/.local/state/allsky-camera \
  --host 127.0.0.1 \
  --port 8080
```

`--host` and `--port` control the web dashboard only; `--config` selects the
settings file and `--state-dir` selects the application data directory.

### Default camera settings

- INDI driver: `indi_asi_ccd`; device: `ZWO CCD ASI120MM`.
- Camera INDI port: `7625`.
- Exposure: 15 seconds; delay between captures: 1 second.
- FITS and JPEG saving enabled; image-directory limit: 5 GB.
- JPEG noise reduction is off by default; median and Gaussian filters are
  available in Camera settings.
- Automatic/default gain is left unchanged. If disabled, a manual gain value
  is required.

Settings are validated when saved. The settings file is written with
owner-only permissions because it can contain S3 credentials.

## Dashboard and source counts

The **Live sky** panel displays the newest saved image. Use the toggle beside
the heading to switch between the live image and the latest annotated image.
Only the most recent annotated preview is kept in the application state
directory; it does not change the timestamped camera images.

Source detection runs on the downloaded FITS frame using Astropy and
Photutils' `DAOStarFinder`. A locally estimated, sigma-clipped background is
subtracted; detections are filtered for point-source sharpness and roundness.
The red markers in the example above show the detections for the included test
image.

These are approximate point-source counts, not calibrated astronomical
measurements. The dashboard displays the latest count and charts every saved
count from the previous six hours, including unusually high or low values.

When an `SQM` device is available on the observatory INDI server at port 7624,
the image timestamp can include the sky-brightness value in `mpsas`, rounded
to two decimal places. This connection is optional; if the server or device
is unavailable, capture continues without the SQM annotation.

## Image storage

Captured files use the `allsky-YYYY-MM-DD-HH-MM-SS` filename format. FITS and
JPEG saving can be enabled independently in Camera settings. Source counts
are calculated from the downloaded FITS frame even when saving FITS is
disabled.

Optional JPEG noise reduction can be disabled or set to a 3x3 median filter,
which is useful for isolated hot pixels, or a light Gaussian blur for general
noise. It affects saved JPEGs and temporary JPEGs created for S3 upload, but
does not alter saved FITS files, source detection, or annotated previews.

Every five minutes, the service checks managed `allsky-*.fits` and
`allsky-*.jpg` files against the configured image-directory limit. If over
the limit, it removes the oldest image sets in batches of approximately
200 MB. Other files and subdirectories are not included in that cleanup, so
timelapse videos are left alone.

## Manual timelapses

In the dashboard's **Timelapse** section, choose a date and select **Generate
timelapse**. The chosen date identifies the beginning of the night: saved
JPEGs from noon on that date up to, but not including, noon the next day are
used. This includes captures after midnight without including the following
afternoon.

FFmpeg creates an H.264 MP4 in:

```text
<image directory>/timelapses/YYYY-MM-DD.mp4
```

The dashboard shows generation status and provides playback and download
controls. Only one generation can run at a time. Generating again for a date
replaces that date's video after successful completion; a failed generation
does not replace an existing video. Generation is manual, not automatic.
Install FFmpeg where the camera service can find it on `PATH`.

## Optional roof-safety check

Set **Safety script** in Camera settings to an executable script. The service
runs it periodically (every five minutes by default): exit code `0` means the
roof is open, exit code `1` means closed, and any other exit code, execution
error, or timeout is treated as unsafe. Capture is skipped while unsafe. With
no script configured, capture is allowed. When S3 uploads are enabled, uploads
are also held until a configured safety check confirms the roof is open.

## Optional S3-compatible uploads

Enable uploads in Camera settings and provide an interval, bucket, object key,
access key ID, secret, and HTTP(S) endpoint. The service uses these configured
credentials and uploads the latest JPEG to the same bucket and key each time,
replacing the previous object. When JPEG saving is disabled, it keeps a
temporary JPEG in the application state directory for upload.

Keep the settings file private. Use credentials with only the permissions
needed to write to the configured object.

## Tests

The tests do not require a connected camera. They include a compressed FITS
regression image at `tests/data/allsky-sample.fits.gz`; the README image is
rendered from this fixture.

Run the suite with:

```sh
uv run python -m unittest discover -s tests -v
```
