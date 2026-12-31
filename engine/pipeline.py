"""End-to-end ALPR pipeline: detect plates -> enhance -> read -> decode."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List

import cv2
import numpy as np

from .detector import PlateBox, PlateDetector, nms
from . import model_registry
from .ort_providers import active_providers
from .plate_format import decode_full
from .reader import parse_plate, pretty, to_persian_digits

try:  # Pillow built with libraqm: Persian shaping + bidi in the frame overlay
    from PIL import features as _pil_features

    _RAQM_OK = bool(_pil_features.check("raqm"))
except Exception:  # pragma: no cover - Pillow missing/older
    _RAQM_OK = False
from .vehicle_gate import VehicleGate, crop_pad
from . import region as region_mod

# A national plate crop is a long strip (~4.5:1); a two-line free-zone plate is
# closer to a square (~1.6:1). Only crops under this aspect are cut in half.
TWO_LINE_MAX_ASPECT = 3.4

# Border trims tried before a two-line crop is cut in half, as a fraction of the
# width and the height. A detector that keeps one extra pixel of the plate's own
# black frame (plate_det_model/"yolo11_plate" does, plate_yolo does not) puts that
# edge in the strip, and the CRNN reads it as a 1: the same Arvand plate then
# gives "17759333" or "77593331" instead of "7759333". Trimming the border first
# is what makes the read independent of the detector.
TWO_LINE_INSET = ((0.0, 0.0), (0.02, 0.02), (0.04, 0.03))


def split_plate_lines(crop: np.ndarray, overlap: float = 0.10) -> tuple[np.ndarray, np.ndarray]:
    """Top and bottom line of a two-line (free-zone) plate crop.

    Arvand/Kish plates print the Persian plate on the upper line and the same
    serial in Latin digits underneath, on a square-ish plate. A whole-plate CRNN
    sees both lines at once and interleaves them, so the split gives it a single
    line of text, which is what it was trained on. The strips overlap slightly so
    a character sitting exactly on the cut survives in both.
    """
    h, w = crop.shape[:2]
    mid = h // 2
    ov = int(h * overlap)
    return crop[0 : min(h, mid + ov), :], crop[max(0, mid - ov) : h, :]


def inset_crop(crop: np.ndarray, fx: float = 0.02, fy: float = 0.02) -> np.ndarray:
    """The crop without a border of ``fx``/``fy`` of its width/height."""
    h, w = crop.shape[:2]
    dx, dy = int(round(w * fx)), int(round(h * fy))
    if h - 2 * dy < 12 or w - 2 * dx < 24:
        return crop
    return crop[dy : h - dy, dx : w - dx]


def plate_read_score(read, freezone: str | None, auto_zone: bool = False) -> tuple[float, float]:
    """How much a decode looks like a real plate; compared as a tuple.

    4  a free-zone serial + a zone code of the selected zone (7759333 @ اروند)
    3  a legal national layout
    2  a legal national layout while a zone is selected — usually the other
       line's edge turned into a stray letter (77ع59333), so one clean line read
       is worth more than this
    1  5-7 characters, at most one of them not a digit
    0  anything else
    """
    if not read.text:
        return (0.0, 0.0)
    zone_mode = bool(freezone and freezone != "national")
    parsed = parse_plate(read.text, freezone, auto_zone)
    if parsed.get("valid") and parsed.get("plate_type") == "freezone":
        return (4.0, read.confidence)
    if parsed.get("valid"):
        return (2.0 if zone_mode else 3.0, read.confidence)
    digits = sum(c.isdigit() for c in read.text)
    if 5 <= len(read.text) <= 7 and digits >= len(read.text) - 1:
        return (1.0, read.confidence)
    return (0.0, read.confidence)


@dataclass
class PlateDetection:
    plate: str            # compact normalised text, e.g. "81و63813"
    display: str          # human readable "81 و 638 - ایران 13"
    parsed: dict          # part1/letter/part2/region/province/usage
    det_conf: float
    ocr_conf: float
    bbox: tuple[int, int, int, int]
    crop: np.ndarray = field(repr=False)
    text: str = ""        # convenience = plate
    track_id: int = 0     # set by the tracker when one is used
    votes: int = 0        # how many frames agreed on this plate
    raw_plate: str = ""   # this frame's own read, before voting
    vehicle: str = ""     # car / bus / truck when the vehicle gate ran
    refined: bool = False # a native-resolution second pass improved the box

    @property
    def score(self) -> float:
        return round(0.5 * self.det_conf + 0.5 * self.ocr_conf, 4)


class ALPREngine:
    """Reusable engine (one per process); thread-safe for concurrent reads."""

    def __init__(
        self,
        model_dir: str,
        det_conf: float = 0.35,
        ocr_conf: float = 0.45,
        threads: int = 0,
        ocr_model: str = model_registry.DEFAULT_MODEL,
        det_model: str = model_registry.DEFAULT_DETECTOR,
        provider: str = "auto",
        torch_device: str = "auto",
    ):
        self.model_dir = model_dir
        self.threads = threads
        # onnxruntime execution provider (auto/cpu/cuda/openvino) and the device
        # for the PyTorch (.pt) models: the dashboard settings pick both per family
        self.provider = (provider or "auto").strip().lower()
        self.torch_device = (torch_device or "auto").strip().lower()
        self.det_model = det_model if model_registry.detector_available(det_model)[0] else model_registry.DEFAULT_DETECTOR
        self.detector = model_registry.detector_build(
            self.det_model, threads, device=self.torch_device, provider=self.provider
        )
        self.veh_model = None
        self.vehicles: VehicleGate | None = None
        veh_path = model_registry.vehicle_path()
        if veh_path:
            try:
                self.vehicles = VehicleGate(veh_path, threads=threads, provider=self.provider)
                self.veh_model = model_registry.DEFAULT_VEHICLE
            except Exception as exc:  # pragma: no cover - model optional
                print(f"[alpr] vehicle gate unavailable: {exc}")
                self.vehicles = None
        self.ocr_model = ocr_model if model_registry.preload(
            ocr_model, model_dir, threads, device=self.torch_device, provider=self.provider
        ) else model_registry.DEFAULT_MODEL
        self.reader = model_registry.build(
            self.ocr_model, model_dir, threads, device=self.torch_device, provider=self.provider
        )
        self._reader_lock = __import__("threading").Lock()
        self.det_conf = det_conf
        self.ocr_conf = ocr_conf
        self._warmup()

    # ----------------------------------------------------------- model switch
    def set_det_model(self, model_id: str) -> bool:
        """Switch the plate detector live; keeps the working one on failure."""
        if not model_id or model_id == self.det_model:
            return True
        ok, why = model_registry.detector_available(model_id)
        if not ok:
            print(f"[alpr] keeping detector {self.det_model}: {why}")
            return False
        try:
            detector = model_registry.detector_build(
                model_id, self.threads, device=self.torch_device, provider=self.provider
            )
            detector.detect(np.zeros((480, 640, 3), dtype=np.uint8), self.det_conf)
        except Exception as exc:
            print(f"[alpr] keeping detector {self.det_model}: {exc}")
            return False
        self.detector = detector
        self.det_model = model_id
        return True

    def set_ocr_model(self, model_id: str) -> bool:
        """Switch the OCR model live; keeps the working one on failure."""
        if not model_id or model_id == self.ocr_model:
            return True
        with self._reader_lock:
            try:
                reader = model_registry.build(
                    model_id, self.model_dir, self.threads,
                    device=self.torch_device, provider=self.provider,
                )
            except Exception as exc:
                print(f"[alpr] keeping {self.ocr_model}: {exc}")
                return False
            self.reader = reader
            self.ocr_model = model_id
            return True

    def set_options(self, provider: str | None = None, torch_device: str | None = None) -> bool:
        """Re-create the sessions on a new provider / torch device, live.

        Device changes need new sessions (an ONNX session is bound to the
        execution provider it was created with). The working models are kept
        when the new ones cannot be built.
        """
        provider = (provider or self.provider or "auto").strip().lower()
        torch_device = (torch_device or self.torch_device or "auto").strip().lower()
        if provider == self.provider and torch_device == self.torch_device:
            return True
        old = (self.provider, self.torch_device)
        self.provider, self.torch_device = provider, torch_device
        try:
            detector = model_registry.detector_build(
                self.det_model, self.threads, device=self.torch_device, provider=self.provider
            )
            detector.detect(np.zeros((480, 640, 3), dtype=np.uint8), self.det_conf)
        except Exception as exc:
            self.provider, self.torch_device = old
            print(f"[alpr] keeping runtime {old} - detector failed on the new one: {exc}")
            return False
        try:
            with self._reader_lock:
                reader = model_registry.build(
                    self.ocr_model, self.model_dir, self.threads,
                    device=self.torch_device, provider=self.provider,
                )
        except Exception as exc:
            self.provider, self.torch_device = old
            print(f"[alpr] keeping runtime {old} - reader failed on the new one: {exc}")
            return False
        self.detector = detector
        with self._reader_lock:
            self.reader = reader
        if self.vehicles is not None:
            try:
                veh_path = model_registry.vehicle_path()
                if veh_path:
                    self.vehicles = VehicleGate(veh_path, threads=self.threads, provider=self.provider)
            except Exception as exc:  # pragma: no cover - model optional
                print(f"[alpr] vehicle gate kept on the old provider: {exc}")
        print(f"[alpr] runtime -> provider={self.provider}, torch_device={self.torch_device} "
              f"(detector {self.detector.providers}, reader {self.reader.providers})")
        return True

    def _warmup(self) -> None:
        """Build TensorRT engines / CUDA kernels once at startup instead of on
        the first real vehicle."""
        import os as _os

        if _os.environ.get("ALPR_WARMUP", "1") in ("0", "false", "False"):
            return
        try:
            dummy = np.zeros((480, 640, 3), dtype=np.uint8)
            self.detector.detect(dummy, self.det_conf)
            self.reader.read(dummy[100:140, 100:300])
        except Exception:
            pass

    def providers(self) -> dict:
        info = active_providers(self.provider)
        info["detector"] = self.detector.providers
        info["reader"] = self.reader.providers
        info["vehicle_gate"] = self.vehicles.providers if self.vehicles else []
        info["veh_model"] = self.veh_model
        info["det_model"] = self.det_model
        info["ocr_model"] = self.ocr_model
        info["ort_provider"] = self.provider
        info["torch_device"] = self.torch_device
        return info


    # ------------------------------------------------------------ box search
    def _search(self, frame: np.ndarray, det_conf: float, use_fallback: bool,
                min_plate_px: int, vehicle_gate: bool, veh_conf: float,
                gate_fallback: bool, region=None) -> tuple[List[PlateBox], dict]:
        """Where to look for plates: whole frame, or inside detected vehicles.

        With the gate on, each vehicle is cropped at native resolution and the
        plate detector runs inside it, so the plate reaches the network with the
        pixels the camera captured instead of a 3x downsampled copy. A vehicle
        label is returned per box so callers can show it.
        """
        tags: dict = {}
        if vehicle_gate and self.vehicles is not None:
            vehicles = self.vehicles.detect(frame, veh_conf)
            if region:
                # Only vehicles inside the region are worth a plate search.
                vehicles = region_mod.filter_boxes(vehicles, region, frame.shape[1], frame.shape[0])
            if vehicles:
                boxes: List[PlateBox] = []
                for v in vehicles:
                    x1, y1, x2, y2 = crop_pad(frame, v)
                    roi = frame[y1:y2, x1:x2]
                    if roi.size == 0:
                        continue
                    for b in self.detector.detect(roi, det_conf, use_fallback=False, min_px=0):
                        boxes.append(
                            PlateBox(x1 + b.x1, y1 + b.y1, x1 + b.x2, y1 + b.y2, b.conf)
                        )
                        tags[(x1 + b.x1, y1 + b.y1, x1 + b.x2, y1 + b.y2)] = v.label
                if boxes:
                    # Two overlapping vehicles (or a truck inside a car box) can
                    # report the same plate twice: keep one box per plate.
                    xyxy = np.array([[b.x1, b.y1, b.x2, b.y2] for b in boxes], dtype=np.float32)
                    scores = np.array([b.conf for b in boxes], dtype=np.float32)
                    keep = nms(xyxy, scores, 0.5)
                    boxes = [boxes[i] for i in keep]
                    boxes.sort(key=lambda b: b.w * b.h, reverse=True)
                    return boxes, tags
            if not gate_fallback:
                return [], tags
        boxes = self.detector.detect(frame, det_conf, use_fallback, min_plate_px)
        if region:
            boxes = region_mod.filter_boxes(boxes, region, frame.shape[1], frame.shape[0])
        return boxes, tags

    def _refine(self, frame: np.ndarray, box: PlateBox, det_conf: float, grow: float = 1.9) -> tuple[PlateBox, bool]:
        """Second plate pass on a native-resolution crop around a coarse box.

        The first pass sees the frame resampled to the detector's input size, so a
        distant plate can lose most of its pixels before detection. Re-running on
        a tight native crop restores them. Keeps the better box of the two.
        """
        cx, cy = (box.x1 + box.x2) // 2, (box.y1 + box.y2) // 2
        w, h = int(box.w * grow), int(box.h * grow)
        x1 = max(0, cx - w // 2)
        y1 = max(0, cy - h // 2)
        x2 = min(frame.shape[1], x1 + w)
        y2 = min(frame.shape[0], y1 + h)
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0 or roi.shape[0] < 16 or roi.shape[1] < 24:
            return box, False
        cands = self.detector.detect(roi, max(0.15, det_conf * 0.6), use_fallback=False)
        if not cands:
            return box, False
        best = max(cands, key=lambda b: b.conf)
        grown = PlateBox(x1 + best.x1, y1 + best.y1, x1 + best.x2, y1 + best.y2, best.conf)
        # Accept the refined box only when it is genuinely better: a plate of the
        # same size with more confidence, or a tighter box with similar confidence.
        if grown.conf > box.conf + 0.03:
            return grown, True
        return box, False

    def process_frame(
        self,
        frame: np.ndarray,
        max_plates: int = 8,
        det_conf: float | None = None,
        ocr_conf: float | None = None,
        min_plate_px: int = 0,
        use_fallback: bool = True,
        freezone: str | None = None,
        auto_zone: bool = True,
        ocr_model: str | None = None,
        det_model: str | None = None,
        vehicle_gate: bool = False,
        veh_conf: float = 0.35,
        gate_fallback: bool = True,
        refine: bool = False,
        refine_below_px: int = 260,
        tracker=None,
        region=None,
    ) -> tuple[List[PlateDetection], float]:
        """Read every plate in one frame.

        Thresholds default to the values the engine was created with, but can be
        overridden per call so the dashboard can change them at runtime.

        ``tracker`` (an ``engine.tracker.PlateTracker``, one per camera) enables
        multi-frame voting: a plate seen on several frames keeps the most-voted
        read instead of whichever frame happened to be decoded first.

        ``region`` is a normalised polygon (0..1 points, see engine/region.py).
        Only detections whose box falls inside it are read, and with the vehicle
        gate on, only vehicles inside it are searched.
        """
        if ocr_model and ocr_model != self.ocr_model:
            self.set_ocr_model(ocr_model)
        if det_model and det_model != self.det_model:
            self.set_det_model(det_model)
        det_conf = self.det_conf if det_conf is None else float(det_conf)
        ocr_conf = self.ocr_conf if ocr_conf is None else float(ocr_conf)
        t0 = time.perf_counter()
        out: List[PlateDetection] = []
        pts = region_mod.normalise(region)
        boxes, tags = self._search(
            frame, det_conf, use_fallback, min_plate_px, vehicle_gate, veh_conf, gate_fallback, pts
        )
        if pts:
            # Re-check after the gate: a refined box can move back out of the ROI.
            boxes = region_mod.filter_boxes(boxes, pts, frame.shape[1], frame.shape[0])
        boxes = boxes[:max_plates]

        refined_flags: dict = {}
        if refine:
            for i, box in enumerate(boxes):
                if box.w < refine_below_px:
                    new_box, changed = self._refine(frame, box, det_conf)
                    if changed:
                        boxes[i] = new_box
                        refined_flags[i] = True

        for idx, box in enumerate(boxes):
            crop = box.crop(frame)
            if crop.size == 0:
                continue
            rd = self._read_plate(crop, ocr_conf, freezone, auto_zone)
            if not rd.text or rd.confidence < ocr_conf:
                continue
            parsed = decode_full(parse_plate(rd.text, freezone, auto_zone), freezone)
            # A plate is 5-10 characters: 8-10 national (2+letter+3+2, "الف" is
            # two) or 5-7 for a free-zone serial + zone code. Anything else is a
            # sign, a watermark or a fragment, never a plate.
            text = parsed.get("compact") or rd.text
            if not 5 <= len(text) <= 10:
                continue
            out.append(
                PlateDetection(
                    plate=text,
                    display=pretty(parsed),
                    parsed=parsed,
                    det_conf=round(box.conf, 4),
                    ocr_conf=round(rd.confidence, 4),
                    bbox=(box.x1, box.y1, box.x2, box.y2),
                    crop=crop,
                    text=text,
                    raw_plate=rd.text,
                    vehicle=parsed.get("vehicle") or tags.get((box.x1, box.y1, box.x2, box.y2), ""),
                    refined=refined_flags.get(idx, False),
                )
            )

        if tracker is not None and out:
            tracker.update(out)
            # A vote can change the text: rebuild the display fields to match.
            for d in out:
                if d.raw_plate and d.plate != d.raw_plate:
                    d.parsed = decode_full(parse_plate(d.plate, freezone, auto_zone), freezone)
                    d.display = pretty(d.parsed)
                    # a voted-in free-zone serial keeps the zone tag («اروند»)
                    d.vehicle = d.parsed.get("vehicle") or d.vehicle

        return out, round((time.perf_counter() - t0) * 1000, 1)

    def _read_plate(self, crop: np.ndarray, ocr_conf: float, freezone: str | None,
                    auto_zone: bool = False):
        """Read a plate crop whole; on a two-line plate read each line instead.

        National plates always decode in one pass. Free-zone plates (Arvand,
        Kish…) print **two** lines — the Persian plate on top, the same serial in
        Latin digits below — and the whole-crop read interleaves them. A national
        strip is ~4.5:1 and never touched; when the crop is square-ish each half
        is read on its own and the best decode wins.

        Length is the discriminator the operators use: a national plate is 8-10
        characters (2 digits + letter + 3 digits + 2-digit code, "الف" is two),
        a free-zone serial is 5-7 (5 digits + zone code, no middle letter).
        """
        zone_mode = bool(freezone and freezone != "national")
        best = self.reader.read_best(crop, ocr_conf)
        if not best.text:
            return best
        best_score = plate_read_score(best, freezone, auto_zone)

        h, w = crop.shape[:2]
        two_line = not (h < 16 or w < 24 or w / max(1, h) > TWO_LINE_MAX_ASPECT)
        # A national plate on a national strip has nothing better to find, and a
        # clean serial + zone code is as good as a two-line read gets.
        if not two_line or best_score[0] >= 4:
            return self._repair_letters(best, best_score, freezone, auto_zone, zone_mode, two_line)[0]

        # A half-line threshold a little under the whole-plate one: the strip
        # is smaller, so each character carries less evidence.
        line_conf = max(0.2, ocr_conf - 0.10)
        # One inference per strip: a clean line separates from a bad one at the
        # first input size, so the multi-size second opinion is only spent
        # below, when nothing parsed at all.
        for cand in self._two_line_crops(crop):
            r = self.reader.read(cand)
            if not r.text or r.confidence < line_conf:
                continue
            s = plate_read_score(r, freezone, auto_zone)
            if s > best_score:
                best, best_score = r, s
            # A clean serial + zone code at plate confidence is as good as a
            # two-line plate gets; do not spend more passes on it.
            if best_score[0] >= 4 and best_score[1] >= 0.8:
                break
        if best_score[0] < 2:
            for cand in self._two_line_crops(crop)[:2]:
                r = self.reader.read_best(cand, line_conf)
                if not r.text or r.confidence < line_conf:
                    continue
                s = plate_read_score(r, freezone, auto_zone)
                if s > best_score:
                    best, best_score = r, s

        return self._repair_letters(best, best_score, freezone, auto_zone, zone_mode, two_line)[0]

    def _repair_letters(self, best, best_score, freezone, auto_zone, zone_mode, two_line: bool = False):
        """Drop a stray letter that turned a free-zone serial into a national read.

        A two-line crop whose lines are read together yields 77ع59333 where the
        plate says 7759333; nothing else parsed, so the digits-only form — checked
        against the zone code table — is the plate.
        """
        # Only a two-line (square-ish) crop can hold a plate the reader
        # interleaved; a national strip that carries a real letter is never
        # rewritten, whatever zone is selected.
        if not two_line or not (zone_mode or auto_zone) or best_score[0] >= 4:
            return best, best_score
        digits = "".join(c for c in best.text if c.isdigit())
        if digits == best.text or len(digits) != 7:
            return best, best_score
        from .reader import PlateRead

        repaired = PlateRead(text=digits, raw=best.raw, confidence=best.confidence)
        s = plate_read_score(repaired, freezone, auto_zone)
        return (repaired, s) if s > best_score else (best, best_score)

    def _two_line_crops(self, crop: np.ndarray) -> list[np.ndarray]:
        """Top and bottom line of a two-line plate, at a few border trims.

        Ordered so the cheapest, commonest case comes first: the plain split,
        then the split of a crop with the black border taken off.
        """
        out: list[np.ndarray] = []
        for fx, fy in TWO_LINE_INSET:
            base = crop if not (fx or fy) else inset_crop(crop, fx, fy)
            for line in split_plate_lines(base):
                if line.size:
                    out.append(line)
        return out

    def process_image(self, bgr: np.ndarray) -> tuple[List[PlateDetection], float]:
        return self.process_frame(bgr)


def _persian_label(frame: np.ndarray, parts, x: int, y: int, ok: bool) -> np.ndarray:
    """Draw a Persian plate badge with PIL (OpenCV cannot shape Persian).

    ``parts`` is a list of runs drawn left-to-right, the way an Iranian plate is
    read: ["81", "ی", "638", "- 44"]. Each run resolves its own bidi — the word
    ``الف`` must be shaped and laid out right-to-left, while the digit runs stay
    left-to-right. Drawing the whole label in one RTL pass fixed the word but
    mirrored the group order ("67 - 345 الف 12"), and no RTL pass at all rendered
    ``الف`` as ``لفا``; a per-run layout is the combination that reads correctly.

    Falls back to OpenCV text when Pillow or the font is unavailable.
    """
    import os

    font_path = os.environ.get(
        "ALPR_LABEL_FONT", os.path.join(os.path.dirname(__file__), "..", "fonts", "Vazirmatn-Bold.ttf")
    )
    if isinstance(parts, str):
        parts = [parts]
    try:
        from PIL import Image, ImageDraw, ImageFont

        if not os.path.exists(font_path):
            raise FileNotFoundError(font_path)
        size = max(14, int(frame.shape[0] / 42))
        font = ImageFont.truetype(font_path, size)
        pad = max(4, size // 4)
        probe = Image.new("RGB", (10, 10))
        draw_probe = ImageDraw.Draw(probe)

        def has_arabic(t: str) -> bool:
            return any("\u0600" <= ch <= "\u06ff" for ch in t)

        def measure(t: str) -> tuple[int, int]:
            kw = {"direction": "rtl", "language": "fa"} if (_RAQM_OK and has_arabic(t)) else {}
            box = draw_probe.textbbox((0, 0), t, font=font, **kw)
            return int(box[2]), int(box[3] or size)

        gap = max(3, size // 5)
        sizes = [measure(t) for t in parts if t]
        if not sizes:
            return frame
        tw = sum(w for w, _h in sizes) + gap * (len(sizes) - 1)
        th = max(h for _w, h in sizes)

        badge = Image.new("RGB", (tw + pad * 2, th + pad * 2), (245, 247, 250))
        d = ImageDraw.Draw(badge)
        d.rectangle([0, 0, badge.width - 1, badge.height - 1], outline=(20, 26, 34), width=2)
        cx = pad
        for t in parts:
            if not t:
                continue
            kw = {"direction": "rtl", "language": "fa"} if (_RAQM_OK and has_arabic(t)) else {}
            d.text((cx, pad - th * 0.15), t, font=font, fill=(16, 20, 26), **kw)
            cx += measure(t)[0] + gap
        badge_arr = np.array(badge)

        bx = max(0, min(x, frame.shape[1] - badge_arr.shape[1]))
        by = max(0, y - badge_arr.shape[0])
        if by + badge_arr.shape[0] <= frame.shape[0] and badge_arr.shape[1] <= frame.shape[1]:
            frame[by : by + badge_arr.shape[0], bx : bx + badge_arr.shape[1]] = cv2.cvtColor(
                badge_arr, cv2.COLOR_RGB2BGR
            )
        return frame
    except Exception:
        text = " ".join(p for p in parts if p)
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        cv2.rectangle(frame, (x, y - th - 8), (x + tw + 8, y), (80, 200, 90), -1)
        cv2.putText(frame, text, (x + 4, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (10, 20, 10), 2)
        return frame


def annotate(frame: np.ndarray, dets: List[PlateDetection]) -> np.ndarray:
    vis = frame.copy()
    for d in dets:
        x1, y1, x2, y2 = d.bbox
        ok = d.parsed.get("valid")
        color = (80, 200, 90) if ok else (60, 170, 240)
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        p = d.parsed
        runs = [to_persian_digits(str(p.get("part1", "") or "")), str(p.get("letter", "") or ""),
                to_persian_digits(str(p.get("part2", "") or ""))]
        runs = [r for r in runs if r]
        if not runs:
            runs = [to_persian_digits(d.plate)]
        if p.get("region"):
            runs.append("- " + to_persian_digits(str(p["region"])))
        vis = _persian_label(vis, runs, x1, y1 - 3, ok)
    return vis
