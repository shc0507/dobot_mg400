"""Trench camera (camera4) measurement for the chip transfer.

- config: settings in config/trench_camera.toml and the base view in config/cameras/trench.json.
- detect: trench lines, wall-top homography and the chip in the trench.
- view: drift check against the base view, turn correction, crucible shift.
- measure: cup lip and held chip against a reference frame.
- register: wrist-camera registration of the trench centre, axis and width.
- stream: go2rtc frames and the camera controls.
- camera: TrenchCamera, the interface of the chip transfer.
"""
