"""Microscope contract routes, camera previews and turret calibration profiles.

The service owns both lease classifications and every device operation. Creating
this app does not start the service, connect devices, or infer operator authority
from a client identifier.
"""

import threading
import time

from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from labkit.errors import ServiceError
from labkit.flask import contract_blueprint
from labkit.lease import validate_client

from .service import MICROSCOPE_PREVIEW_INTERVAL


def create_app(service, *, base_path="/"):
    """Expose the shared contract, camera reads and turret calibration actions."""
    blueprint = contract_blueprint(service, base_path=base_path, lease=service.lease)
    prefix = base_path.rstrip("/")
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.register_blueprint(blueprint)
    # The CLI has six workers. Bound long-lived responses to leave workers for
    # state and control requests; individual frame reads also remain bounded.
    stream_slots = threading.BoundedSemaphore(4)

    @app.before_request
    def access():
        if request.path == prefix + "/api/turret-calibration/upload":
            # JSON can escape each profile byte as 6 bytes. The decoded profile
            # retains its separate 2 MiB limit in the profile store.
            request.max_content_length = 12 * 1024 * 1024 + 64 * 1024
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.mimetype != "application/json":
                raise ServiceError(415, "Expected Content-Type: application/json.")
            validate_client(request.headers.get("X-MG400-Client"))

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' blob:; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'self'"
        )
        return response

    @app.errorhandler(ServiceError)
    def service_error(error):
        return jsonify(error=error.message), error.status

    @app.errorhandler(ValueError)
    def invalid_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    def body():
        value = request.get_json()
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object.")
        return value

    def state():
        return {**service.snapshot(), "lease": service.lease.snapshot()}

    def camera_arguments(camera):
        if camera not in ("microscope", "side"):
            raise ValueError("Unknown microscope camera")
        if set(request.args) - {"after_id"}:
            raise ValueError("Unexpected camera query parameter")
        if len(request.args.getlist("after_id")) > 1:
            raise ValueError("Only one frame cursor is allowed")
        value = request.args.get("after_id")
        if value is None:
            return None
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            raise ValueError("after_id must be a nonnegative integer")
        number = int(value)
        if number >= 2**63:
            raise ValueError("after_id exceeds the frame cursor limit")
        return number

    @app.get(prefix + "/api/camera/<camera>/frame.jpg")
    def camera_frame(camera):
        after_id = camera_arguments(camera)
        if request.method == "HEAD":
            return Response(mimetype="image/jpeg")
        frame = service.read_frame(camera, after_id=after_id, timeout=0.5)
        if frame is None:
            return Response(status=204)
        return Response(
            frame.jpeg,
            mimetype="image/jpeg",
            headers={
                "X-Frame-Id": str(frame.frame_id),
                "X-Captured-At": str(frame.captured_at),
            },
        )

    @app.get(prefix + "/api/camera/microscope/diagnostics")
    def camera_diagnostics():
        if request.args:
            raise ValueError("Camera diagnostics take no query parameters")
        if request.method == "HEAD":
            return Response(mimetype="application/json")
        return jsonify(service.camera_diagnostics())

    @app.get(prefix + "/api/camera/microscope/settings")
    def camera_settings():
        if request.args:
            raise ValueError("Camera settings take no query parameters")
        if request.method == "HEAD":
            return Response(mimetype="application/json")
        return jsonify(service.camera_settings())

    @app.get(prefix + "/api/camera/<camera>/still.png")
    def camera_still(camera):
        if camera_arguments(camera) is not None:
            raise ValueError("A still takes no frame cursor")
        if request.method == "HEAD":
            return Response(mimetype="image/png")
        frame = service.read_frame(camera, timeout=0.5, png=True)
        if frame is None:
            return Response(status=204)
        return Response(
            frame.jpeg,
            mimetype="image/png",
            headers={
                "X-Frame-Id": str(frame.frame_id),
                "X-Captured-At": str(frame.captured_at),
            },
        )

    @app.get(
        prefix + "/api/camera/microscope/full.mjpeg",
        defaults={"camera": "microscope", "native": True},
    )
    @app.get(prefix + "/api/camera/<camera>/mjpeg")
    def camera_stream(camera, native=False):
        after_id = camera_arguments(camera)
        options = {"native_preview": True} if native else {}
        if request.method == "HEAD":
            return Response(content_type="multipart/x-mixed-replace; boundary=frame")
        if not stream_slots.acquire(blocking=False):
            raise ServiceError(503, "Preview streams are busy; close another preview")
        closed = threading.Event()
        release_lock = threading.Lock()

        def release():
            with release_lock:
                if not closed.is_set():
                    closed.set()
                    stream_slots.release()

        try:
            read_started = time.monotonic()
            first = service.read_frame(
                camera, after_id=after_id, timeout=0.5, preview=True, **options
            )
            if first is None:
                raise ServiceError(503, "No microscope frame is available")
        except BaseException:
            release()
            raise

        def frames():
            # Include frame waiting and encoding in the native preview period.
            frame = first
            cursor = after_id
            next_read = read_started + MICROSCOPE_PREVIEW_INTERVAL
            try:
                while not closed.is_set():
                    if frame is not None and (
                        not native or cursor is None or frame.frame_id > cursor
                    ):
                        yield (
                            b"--frame\r\nContent-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(frame.jpeg)}\r\n".encode("ascii")
                            + f"X-Frame-Id: {frame.frame_id}\r\n".encode("ascii")
                            + f"X-Captured-At: {frame.captured_at}\r\n\r\n".encode("ascii")
                            + frame.jpeg
                            + b"\r\n"
                        )
                        cursor = frame.frame_id
                    elif not native and closed.wait(0.1):
                        break
                    if native and closed.wait(max(0.0, next_read - time.monotonic())):
                        break
                    next_read = time.monotonic() + MICROSCOPE_PREVIEW_INTERVAL
                    frame = service.read_frame(
                        camera, after_id=cursor, timeout=0.5, preview=True, **options
                    )
            except (ServiceError, RuntimeError):
                # Headers are already sent. End this view; never retry devices.
                return
            finally:
                release()

        try:
            response = Response(frames(), content_type="multipart/x-mixed-replace; boundary=frame")
            # A response can close before its generator ever runs.
            response.call_on_close(release)
        except BaseException:
            release()
            raise
        return response

    @app.get(prefix + "/api/turret-calibration")
    def turret_calibration_state():
        return jsonify(service.turret_calibration_state())

    @app.get(prefix + "/api/focus-travel-limit")
    def focus_travel_limit():
        return jsonify(service.focus_travel_limit())

    @app.post(prefix + "/api/focus-travel-limit")
    def set_focus_travel_limit():
        return jsonify(service.set_focus_travel_limit(body(), request.headers["X-MG400-Client"]))

    @app.get(prefix + "/api/autofocus-settings")
    def autofocus_settings():
        return jsonify(service.autofocus_settings())

    @app.post(prefix + "/api/autofocus-settings")
    def set_autofocus_settings():
        return jsonify(service.set_autofocus_settings(body(), request.headers["X-MG400-Client"]))

    @app.post(prefix + "/api/turret-calibration/<action>")
    def turret_calibration_action(action):
        return jsonify(
            service.turret_calibration_action(action, body(), request.headers["X-MG400-Client"])
        )

    @app.get(prefix + "/api/turret-calibration/profile/<ident>")
    def turret_calibration_profile(ident):
        return Response(
            service.turret_calibration_profile(ident),
            mimetype="application/json",
            headers={"Content-Disposition": 'attachment; filename="turret-profile.json"'},
        )

    return app
