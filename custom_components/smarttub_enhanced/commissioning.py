"""Physical lighting commissioning, independent of Home Assistant UI."""
import asyncio
import logging
from time import monotonic

_LOGGER = logging.getLogger(__name__)
IDLE_SECONDS = 180
SETTLE_SECONDS = 4
READBACK_SECONDS = 10
WRITE_TIMEOUT = 8
DIMMING_READBACK_SECONDS = 20
FIRST_PROBES = (100, 66, 33, 1, 50)
STATIC_MODES = ("RED", "GREEN", "BLUE", "PURPLE", "ORANGE", "YELLOW", "AQUA", "WHITE", "AMBER")
DYNAMIC_MODES = ("HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL", "HIGH_SPEED_COLOR_WHEEL",
                 "FULL_DYNAMIC_RGB", "PARTY", "COLOR_WHEEL")
PROBES = (100, 1, 99, 33, 67, 34, 75, 25, 66, 10, 50)


def zone_label(light):
    for key in ("zoneType", "zoneName", "lightType", "type", "name", "location", "description"):
        value = light.properties.get(key)
        if isinstance(value, str) and value:
            if "INTERIOR" in value.upper() or "EXTERIOR" in value.upper():
                return value
    for key in ("zoneType", "zoneName", "lightType", "type", "name"):
        value = light.properties.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def ordered_zones(lights):
    def rank(light):
        label = zone_label(light).upper()
        return (0 if "INTERIOR" in label else 2 if "EXTERIOR" in label else 1, str(light.zone))
    return sorted(lights, key=rank)


def mode_plan(label, colour_changing=True):
    if not colour_changing:
        return ("ON", "WHITE")
    if "EXTERIOR" in label.upper():
        return ("ON",) + STATIC_MODES + DYNAMIC_MODES
    return STATIC_MODES + ("ON",) + DYNAMIC_MODES


def dimming_candidates(outcomes, label, colour_changing=True):
    """Only verified steady modes; prefer RED or exterior ON."""
    if not colour_changing:
        return tuple(mode for mode in ("ON", "WHITE") if outcomes.get(mode) == "verified")
    order = (("ON",) + STATIC_MODES if "EXTERIOR" in label.upper()
             else STATIC_MODES + ("ON",))
    return tuple(mode for mode in order if outcomes.get(mode) == "verified")


def mode_progress(mode, plan):
    """Return stage number and the position within static/ON or dynamic tests."""
    dynamic = mode in DYNAMIC_MODES
    group = [item for item in plan if (item in DYNAMIC_MODES) == dynamic]
    return (2 if dynamic else 1, group.index(mode) + 1, len(group))


def build_profile(outcomes, probes, physical_dimming, colour_changing=None):
    """Only confirmed physical modes and defensible brightness levels are exposed."""
    modes = [mode for mode, result in outcomes.items() if result == "verified"]
    if colour_changing is False:
        modes = [mode for mode in modes if mode in ("ON", "WHITE")]
    default = next((mode for mode in STATIC_MODES if mode in modes),
                   "ON" if "ON" in modes else modes[0] if modes else "")
    levels = {int(k): v for k, v in probes.items() if type(v) is int and 1 <= v <= 100}
    dimming, steps = "on_off", []
    if physical_dimming and len(levels) == len(PROBES) and set(levels) == set(PROBES):
        if all(k == v for k, v in levels.items()):
            dimming = "continuous"
        else:
            # Only send levels actually confirmed as exact command/readback pairs.
            candidates = sorted(k for k, v in levels.items() if k == v)
            if len(candidates) >= 2 and candidates[-1] == 100 and all(
                v == next((x for x in candidates if x >= k), candidates[-1])
                for k, v in levels.items()
            ):
                dimming, steps = "stepped", candidates
    if colour_changing is False and "ON" in modes:
        default = "ON"
    return {"modes": modes, "default_mode": default, "dimming": dimming, "steps": steps,
            "colour_changing": colour_changing,
            "mode_results": dict(outcomes), "brightness_samples": dict(probes),
            "physical_dimming": bool(physical_dimming)}


def classify_samples(samples):
    """Infer only from repeatable sampled command/readback pairs, not HTTP acceptance."""
    values = {int(k): v for k, v in samples.items() if type(v) is int and 1 <= v <= 100}
    if set(values) != set(PROBES) or len(set(values.values())) < 2:
        return {"dimming": "unverified", "steps": []}
    if all(k == v for k, v in values.items()):
        return {"dimming": "continuous", "steps": []}
    exact = sorted(k for k, v in values.items() if k == v)
    if len(exact) >= 3 and all(v == max(exact[0], min(exact[-1], k)) for k, v in values.items()):
        return {"dimming": "restricted", "steps": [], "minimum": exact[0], "maximum": exact[-1]}
    if len(exact) >= 2 and all(v == next((x for x in exact if x >= k), exact[-1])
                                for k, v in values.items()):
        return {"dimming": "stepped", "steps": exact}
    return {"dimming": "unverified", "steps": []}


def recommend_dimming(records):
    """Classify direct remote control, not the physical panel's capabilities.

    Only clean, two-endpoint readbacks are eligible. An unchanged response can
    mean a rejected intermediate command or rounding to the current level.
    Mode-only is a recommendation, not proof that hardware cannot dim.
    """
    unknown = {"dimming": "unverified", "steps": []}
    if not records or any(r["outcome"] == "uncertain" for r in records):
        return unknown
    samples = {r["requested"]: r["actual"] for r in records}
    changed = [r for r in records if r["outcome"] == "changed"]
    if not changed:
        ignored = {r["requested"] for r in records if r["outcome"] == "unchanged"}
        if set(FIRST_PROBES) <= set(samples) and len(ignored) >= 3:
            return {"dimming": "mode_only", "steps": [],
                    "reason": "Repeated accepted brightness requests left both endpoints unchanged"}
        return unknown
    if not set(PROBES) <= set(samples):
        return unknown
    # A result must be reproducible across different starting levels.
    exact_changes = {r["requested"] for r in changed if r["actual"] == r["requested"]}
    exact = sorted(exact_changes)
    if all(r["requested"] == r["actual"] for r in records) and {1, 100} <= exact_changes:
        return {"dimming": "continuous", "steps": []}
    if len(exact) >= 3 and all(r["actual"] == max(exact[0], min(exact[-1], r["requested"]))
                               for r in records):
        return {"dimming": "restricted", "steps": [], "minimum": exact[0], "maximum": exact[-1]}
    # Both rounding and ignored intermediate commands are allowed. Only levels
    # reached by an exact request from a different baseline may be sent later.
    if len(exact) >= 2 and all(r["actual"] in exact_changes for r in records):
        return {"dimming": "stepped", "steps": exact,
                "reason": "Exact remotely reachable steps; intermediate commands may round or be ignored"}
    return unknown


def scan_plan(outcomes, label, colour_changing=True):
    """One representative steady mode followed by every verified dynamic mode."""
    steady = dimming_candidates(outcomes, label, colour_changing)
    return tuple(steady[:1]) + tuple(mode for mode in DYNAMIC_MODES
                                     if colour_changing and outcomes.get(mode) == "verified")


def assessment_summary(assessments):
    rows = []
    for mode, result in assessments.items():
        kind = result["dimming"]
        if kind == "stepped":
            label = "steps " + "/".join(map(str, result["steps"])) + "%"
        elif kind == "restricted":
            label = f'{result["minimum"]}–{result["maximum"]}% (sampled)'
        elif kind == "continuous":
            label = "1–100% (sampled)"
        elif kind == "mode_only":
            label = "Mode only recommended (remote dimming did not respond)"
        elif kind == "experimental":
            label = "Experimental dimming (not verified)"
        else:
            label = "dimming unverified"
        rows.append(f"{mode}: {label}")
    return "; ".join(rows) or "No dimming assessment"


def dimming_summary(profile):
    """Short user-facing capability description independent of translations."""
    if profile["dimming"] == "continuous":
        return "Continuous dimming (1–100%, sampled)"
    if profile["dimming"] == "stepped":
        return "Stepped dimming (" + ", ".join(f"{x}%" for x in profile["steps"]) + ")"
    return "On/off only (dimming not fully verified)"


class CommissioningSession:
    """Exclusive lighting access, bounded requests and idle cleanup."""
    def __init__(self, manager, zones):
        self.manager = manager
        self.zones = list(zones)
        self.closed = False
        self.started = False
        self._off_verified = False
        self.cleanup_ok = None
        self._lock = asyncio.Lock()
        self._last_activity = monotonic()
        self._watchdog = None

    def acquire(self):
        manager = self.manager
        task = manager._tasks.get("lights")
        if (
            manager.reload_pending
            or manager.commissioning is not None
            or manager._pending["lights"]
            or manager._uncertain["lights"]
            or (task is not None and not task.done())
        ):
            return False
        manager.commissioning = self
        manager._revision["lights"] += 1
        self._watchdog = manager._spawn(self._watch(), "smarttub_commissioning_watchdog")
        return True

    async def _watch(self):
        try:
            while not self.closed:
                await asyncio.sleep(5)
                if monotonic() - self._last_activity >= IDLE_SECONDS:
                    await self.close(cleanup=True, idle_only=True)
        except asyncio.CancelledError:
            raise

    def _check(self):
        if self.closed or self.manager.commissioning is not self:
            raise RuntimeError("Commissioning session expired")
        self._last_activity = monotonic()

    async def _read(self):
        fresh = await self.manager._read("lights")
        if not fresh or set(fresh) != set(self.zones):
            raise ValueError("Lighting zones changed during commissioning")
        return fresh

    async def _write(self, zone, mode, level=None):
        body = {"mode": mode}
        if level is not None:
            body["intensity"] = level
        async with asyncio.timeout(WRITE_TIMEOUT):
            await self.manager.spa.request("PATCH", f"lights/{zone}", body)

    def _all_off(self, fresh):
        return bool(fresh) and set(fresh) == set(self.zones) and all(
            item.intensity == 0 for item in fresh.values()
        )

    async def verify_off(self):
        """Initial gate: only read; never send an OFF command on user's behalf."""
        async with self._lock:
            self._check()
            self._off_verified = False
            try:
                first = await self._read()
                if not self._all_off(first):
                    return False
                await asyncio.sleep(1)
                self._off_verified = self._all_off(await self._read())
                return self._off_verified
            except Exception:
                return False
            finally:
                self._last_activity = monotonic()

    async def send_mode(self, zone, mode):
        async with self._lock:
            self._check()
            if not self._off_verified:
                return "Initial all-off verification required"
            # Set before first write, so abandoned or ambiguous writes get cleanup.
            self.started = True
            try:
                await self._write(zone, "OFF", 0)
                await asyncio.sleep(0.5)
                await self._write(zone, mode, 100)
            except Exception as err:
                return self.manager._error_label(err)
            finally:
                self._last_activity = monotonic()
            return None

    async def verify_mode(self, zone, mode):
        """Physical Yes is necessary but a matching API mode must also be reported."""
        async with self._lock:
            self._check()
            try:
                async with asyncio.timeout(READBACK_SECONDS):
                    while True:
                        try:
                            item = (await self._read()).get(zone)
                        except Exception:
                            item = None
                        if item is not None and item.mode.name == mode and item.intensity > 0:
                            return True
                        await asyncio.sleep(1)
            except TimeoutError:
                return False
            finally:
                self._last_activity = monotonic()

    async def probe(self, zone, mode, level):
        """Do not mistake stale previous intensity for a rounded response."""
        async with self._lock:
            self._check()
            if mode not in STATIC_MODES + ("ON",) + DYNAMIC_MODES:
                return None
            if not self._off_verified:
                return None
            self.started = True
            try:
                before = (await self._read()).get(zone)
                if before is None:
                    return None
                baseline = before.intensity if before.mode.name == mode else None
                await self._write(zone, mode, level)
                accepted = monotonic()
                previous, consecutive = None, 0
                async with asyncio.timeout(READBACK_SECONDS):
                    while True:
                        try:
                            item = (await self._read()).get(zone)
                        except Exception:
                            item = None
                        value = item.intensity if item is not None and item.mode.name == mode else None
                        if (monotonic() - accepted >= SETTLE_SECONDS
                                and type(value) is int and 1 <= value <= 100
                                and (value == level or value != baseline)):
                            consecutive = consecutive + 1 if value == previous else 1
                            previous = value
                            if consecutive >= 2:
                                return value
                        else:
                            previous, consecutive = None, 0
                        await asyncio.sleep(1)
            except Exception:
                return None
            finally:
                self._last_activity = monotonic()

    async def scan_brightness(self, zone, mode, initial, progress):
        """Automatically assess the remaining levels, preserving uncertain samples.

        Initial 100% and 1% observations must be verified. One bounded retry
        from a known anchor is allowed for ambiguous readback; no extra OFF
        commands are inserted between brightness levels.
        """
        if mode not in STATIC_MODES + ("ON",):
            raise ValueError("Dimming requires a steady mode")
        samples = dict(initial)
        if samples.get("100") != 100 or not (
            type(samples.get("1")) is int and 1 <= samples["1"] < 100
        ):
            raise ValueError("Full and low brightness baselines are required")
        progress(len(samples) / len(PROBES))
        for level in PROBES[2:]:
            value = await self.probe(zone, mode, level)
            if value is None:
                # Use a previously verified exact level different from the
                # likely result. The low anchor may be a rounded value, so
                # send its original known request, not an assumed mapping.
                anchor_request = 1 if level >= 50 else 100
                expected_anchor = samples[str(anchor_request)]
                anchor = await self.probe(zone, mode, anchor_request)
                if anchor == expected_anchor:
                    value = await self.probe(zone, mode, level)
            samples[str(level)] = value
            progress(len(samples) / len(PROBES))
        return samples

    async def _activate_for_scan(self, zone, mode):
        """Verify a stable positive mode; prefer mode-only for dynamic effects."""
        async with self._lock:
            self._check()
            if not self._off_verified:
                return None, None
            self.started = True
            # A same-mode readback cannot prove that a mode-only activation was applied.
            # Prefer combined in that case; discovery already verified the mode itself.
            try:
                before = (await self._read()).get(zone)
            except Exception:
                return None, None
            if before is None:
                return None, None
            transition = before.mode.name != mode or before.intensity == 0
            methods = ("mode_only", "combined") if mode in DYNAMIC_MODES and transition else ("combined",)
            try:
                for method in methods:
                    try:
                        await self._write(zone, mode, None if method == "mode_only" else 100)
                    except Exception:
                        return None, None
                    try:
                        accepted = monotonic()
                        previous, consecutive = None, 0
                        async with asyncio.timeout(READBACK_SECONDS):
                            while True:
                                try:
                                    item = (await self._read()).get(zone)
                                except Exception:
                                    item = None
                                value = item.intensity if item is not None and item.mode.name == mode else None
                                if monotonic() - accepted >= SETTLE_SECONDS and type(value) is int and 1 <= value <= 100:
                                    consecutive = consecutive + 1 if value == previous else 1
                                    previous = value
                                    if consecutive >= 2:
                                        return method, value
                                else:
                                    consecutive = 0
                                await asyncio.sleep(1)
                    except TimeoutError:
                        continue
                    except Exception:
                        return None, None
                return None, None
            finally:
                self._last_activity = monotonic()

    async def _probe_evidence(self, zone, mode, level):
        """Distinguish clean ignored writes from missing/conflicting/failed reads."""
        result = {"requested": level, "before": None, "actual": None,
                  "outcome": "uncertain", "reason": None}
        async with self._lock:
            self._check()
            if not self._off_verified:
                return result
            self.started = True
            try:
                before = (await self._read()).get(zone)
                if (
                    before is None or before.mode.name != mode
                    or type(before.intensity) is not int or not 1 <= before.intensity <= 100
                ):
                    result["reason"] = "No active same-mode baseline"
                    return result
                baseline = before.intensity
                result["before"] = baseline
                await self._write(zone, mode, level)
                accepted = monotonic()
                previous, consecutive = None, 0
                clean = True
                saw_change = False
                while monotonic() - accepted < DIMMING_READBACK_SECONDS:
                    try:
                        item = (await self._read()).get(zone)
                        value = item.intensity if item is not None and item.mode.name == mode else None
                    except Exception:
                        value = None
                    if type(value) is not int or not 1 <= value <= 100:
                        clean = False
                        consecutive = 0
                    else:
                        saw_change |= value != baseline
                        if monotonic() - accepted >= SETTLE_SECONDS:
                            consecutive = consecutive + 1 if value == previous else 1
                            previous = value
                            if consecutive >= 2 and (value != baseline or value == level):
                                break
                    await asyncio.sleep(1)
                if consecutive < 2 or not clean:
                    result["reason"] = "Unstable or incomplete readback"
                    return result
                # Confirm the independent fullStatus view before classifying.
                async with asyncio.timeout(WRITE_TIMEOUT):
                    full = await self.manager.spa.get_status_full()
                if not full.lights_complete or {x.zone for x in full.lights} != set(self.zones):
                    result["reason"] = "Incomplete or changed light inventory"
                    return result
                item = next((x for x in full.lights if x.zone == zone), None)
                if item is None or item.mode.name != mode or item.intensity != previous:
                    result["reason"] = "Endpoints disagree"
                    return result
                result["actual"] = previous
                if previous != baseline:
                    result["outcome"] = "changed"
                elif saw_change:
                    result["reason"] = "Transient change returned to baseline"
                elif previous == level:
                    result["outcome"] = "already_at_target"
                else:
                    result["outcome"] = "unchanged"
                return result
            except Exception as err:
                result["reason"] = self.manager._error_label(err)
                return result
            finally:
                self._last_activity = monotonic()

    async def assess_all(self, zone, modes, progress):
        """One generic scan; recommendations are saved only after user review."""
        assessments = {}
        total = len(modes)
        for index, mode in enumerate(modes):
            method, baseline = await self._activate_for_scan(zone, mode)
            records = []
            result = {"dimming": "unverified", "steps": [],
                      "activation": method or "combined", "activation_intensity": baseline,
                      "brightness_method": "combined", "samples": {},
                      "probe_evidence": records, "activation_verified": method is not None}
            assessments[mode] = result
            if method is not None:
                # Always try exact common steps before deciding a mode has
                # limited control. This includes static/white and dynamic modes.
                for position, level in enumerate(FIRST_PROBES):
                    records.append(await self._probe_evidence(zone, mode, level))
                    progress((index + (position + 1) / 25) / total)
                if any(r["outcome"] == "changed" for r in records):
                    for position, level in enumerate(k for k in PROBES if k not in FIRST_PROBES):
                        records.append(await self._probe_evidence(zone, mode, level))
                        progress((index + (6 + position) / 25) / total)
                    preliminary = recommend_dimming(records)
                    # Check repeatability in both directions, using only this
                    # effect. No static-colour detour or deliberate OFF.
                    if all(r["requested"] == r["actual"] for r in records):
                        recall = [1, 100]
                    elif preliminary["dimming"] == "stepped":
                        recall = preliminary["steps"]
                    elif preliminary["dimming"] == "restricted":
                        recall = [preliminary["minimum"], preliminary["maximum"]]
                    elif preliminary["dimming"] == "continuous":
                        recall = [1, 100]
                    else:
                        # A level already present during the scan is not yet
                        # proof it can be recalled. Try exact observed values.
                        recall = sorted({r["actual"] for r in records
                                         if r["actual"] is not None and r["outcome"] != "uncertain"})
                    # First anchor to a different candidate, then recall every
                    # candidate once and return to the first. Bounded scan.
                    if len(recall) >= 2:
                        recall = [recall[-1], *recall, recall[0]]
                        for position, level in enumerate(recall):
                            evidence = await self._probe_evidence(zone, mode, level)
                            records.append(evidence)
                            progress((index + min(0.99, (12 + position) / 25)) / total)
                    recommendation = recommend_dimming(records)
                    # All explicit recall attempts must return their exact
                    # targets before advertising a verified range or steps.
                    if len(recall) >= 2 and any(r["actual"] != r["requested"] for r in records[-len(recall):]):
                        recommendation = {"dimming": "unverified", "steps": [],
                                          "reason": "Exact level recall failed"}
                else:
                    recommendation = recommend_dimming(records)
                result.update(recommendation)
                result["samples"] = {str(r["requested"]): r["actual"] for r in records}
            result["recommended_dimming"] = result["dimming"]
            progress((index + 1) / total)
        return assessments

    async def _off(self):
        """Best effort cleanup; verify all originally discovered zones are off."""
        for zone in self.zones:
            try:
                await self._write(zone, "OFF", 0)
            except Exception:
                pass
        # Readback is authoritative even if an OFF write returned an error.
        try:
            async with asyncio.timeout(READBACK_SECONDS):
                consecutive = 0
                while True:
                    try:
                        fresh = await self._read()
                        consecutive = consecutive + 1 if self._all_off(fresh) else 0
                        if consecutive >= 2:
                            return True
                    except Exception:
                        consecutive = 0
                    await asyncio.sleep(1)
        except TimeoutError:
            return False

    async def reset_all(self):
        async with self._lock:
            self._check()
            self._off_verified = False
            try:
                return await self._off()
            finally:
                self._last_activity = monotonic()

    async def close(self, cleanup=True, idle_only=False):
        async with self._lock:
            if self.closed:
                return self.cleanup_ok
            if idle_only and monotonic() - self._last_activity < IDLE_SECONDS:
                return None
            try:
                if cleanup and self.started:
                    self.cleanup_ok = await self._off()
                    if not self.cleanup_ok:
                        _LOGGER.warning("Commissioning cleanup not confirmed; check spa lights in official app")
                else:
                    self.cleanup_ok = True
                return self.cleanup_ok
            finally:
                self.closed = True
                if self.manager.commissioning is self:
                    self.manager.commissioning = None
                    self.manager._revision["lights"] += 1
                    self.manager._notify()
                if self._watchdog is not None and self._watchdog is not asyncio.current_task():
                    self._watchdog.cancel()
