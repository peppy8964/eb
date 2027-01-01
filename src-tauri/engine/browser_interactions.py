from __future__ import annotations
"""Phase 2 extracted browser subsystem. Runtime dependencies bound by engine adapter."""

class HumanKinematics:
    """Simulates brisk, natural human pointer curves (cubic Bézier) and digraph typing."""

    def __init__(self, typing_wpm: int = 62):
        self.x = random.uniform(380.0, 720.0)
        self.y = random.uniform(260.0, 520.0)
        chars_per_sec = max(3.5, (typing_wpm * 5.0) / 60.0)
        self.base_flight = 1.0 / chars_per_sec

    @staticmethod
    def _cubic_bezier(
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        p3: tuple[float, float],
        t: float,
    ) -> tuple[float, float]:
        u = 1.0 - t
        tt = t * t
        uu = u * u
        uuu = uu * u
        ttt = tt * t
        x = uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0]
        y = uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1]
        return x, y

    @staticmethod
    def _min_jerk_progress(tau: float) -> float:
        return tau**3 * (10.0 - 15.0 * tau + 6.0 * tau**2)

    def move_to(self, page, target_x: float, target_y: float) -> None:
        ensure_foreground_focus(page)
        if not SIMULATE_HUMAN_TIMING:
            page.mouse.move(target_x, target_y)
            self.x, self.y = target_x, target_y
            return

        vp = page.viewport_size or {"width": 1280, "height": 900}
        max_w = max(100, vp["width"] - 2)
        max_h = max(100, vp["height"] - 2)

        start = (self.x, self.y)
        end = (max(2.0, min(max_w, target_x)), max(2.0, min(max_h, target_y)))
        dist = math.hypot(end[0] - start[0], end[1] - start[1])
        if dist < 3.0:
            return

        dx = end[0] - start[0]
        dy = end[1] - start[1]
        nx, ny = -dy / dist, dx / dist
        arc_mag = min(70.0, dist * random.uniform(0.06, 0.18)) * random.choice([-1.0, 1.0])

        c1 = (
            start[0] + dx * random.uniform(0.24, 0.38) + nx * arc_mag * random.uniform(0.5, 1.0),
            start[1] + dy * random.uniform(0.24, 0.38) + ny * arc_mag * random.uniform(0.5, 1.0),
        )
        c2 = (
            start[0] + dx * random.uniform(0.62, 0.80) + nx * arc_mag * random.uniform(0.2, 0.5),
            start[1] + dy * random.uniform(0.62, 0.80) + ny * arc_mag * random.uniform(0.2, 0.5),
        )

        steps = max(8, min(20, int(dist / 35.0) + random.randint(4, 7)))
        total_duration = max(0.09, min(0.32, (dist / 2400.0) + random.uniform(0.06, 0.14)))
        step_sleep = total_duration / steps

        for i in range(1, steps + 1):
            tau = i / steps
            t = self._min_jerk_progress(tau)
            px, py = self._cubic_bezier(start, c1, c2, end, t)
            px = max(2.0, min(max_w, px + random.uniform(-0.5, 0.5)))
            py = max(2.0, min(max_h, py + random.uniform(-0.5, 0.5)))
            page.mouse.move(px, py)
            time.sleep(step_sleep * random.uniform(0.8, 1.2))

        self.x, self.y = end

    def click_locator(self, page, loc) -> None:
        ensure_foreground_focus(page)
        loc.scroll_into_view_if_needed(timeout=3000)
        box = loc.bounding_box()
        if box and box["width"] > 0 and box["height"] > 0:
            tx = box["x"] + box["width"] * random.uniform(0.30, 0.70)
            ty = box["y"] + box["height"] * random.uniform(0.30, 0.70)
            self.move_to(page, tx, ty)
            if SIMULATE_HUMAN_TIMING:
                time.sleep(random.uniform(0.03, 0.09))
            page.mouse.down()
            time.sleep(random.uniform(0.035, 0.085))
            page.mouse.up()
        else:
            loc.click(timeout=5000)

    def _press_key_with_dwell(self, page, loc, ch: str) -> None:
        dwell = random.uniform(0.028, 0.068)
        try:
            page.keyboard.down(ch)
            time.sleep(dwell)
            page.keyboard.up(ch)
        except Exception:
            loc.press_sequentially(ch, delay=int(dwell * 1000))

    def type_text(self, page, loc, text: str) -> None:
        self.click_locator(page, loc)
        time.sleep(random.uniform(0.08, 0.18))

        page.keyboard.press("Control+A")
        time.sleep(random.uniform(0.03, 0.08))
        page.keyboard.press("Backspace")
        time.sleep(random.uniform(0.07, 0.15))

        text_str = str(text)
        for i, ch in enumerate(text_str):
            self._press_key_with_dwell(page, loc, ch)
            if SIMULATE_HUMAN_TIMING and i < len(text_str) - 1:
                next_ch = text_str[i + 1]
                digraph = (ch + next_ch).lower()
                flight = random.lognormvariate(math.log(self.base_flight), 0.28)
                if digraph in COMMON_DIGRAPHS:
                    flight *= random.uniform(0.62, 0.78)
                elif next_ch.isupper() or not next_ch.isalnum():
                    flight *= random.uniform(1.15, 1.45)
                time.sleep(max(0.018, min(0.24, flight)))

    def smooth_wheel_scroll(self, page, delta_y: int) -> None:
        ensure_foreground_focus(page)
        direction = 1 if delta_y >= 0 else -1
        remaining = abs(delta_y)
        while remaining > 0:
            chunk = min(remaining, random.randint(95, 180))
            page.mouse.wheel(0, direction * chunk)
            remaining -= chunk
            time.sleep(random.uniform(0.02, 0.055))


class HumanKinematics:
    """Simulates brisk, natural human pointer curves (cubic Bézier) and digraph typing."""

    def __init__(self, typing_wpm: int = 62):
        self.x = random.uniform(380.0, 720.0)
        self.y = random.uniform(260.0, 520.0)
        chars_per_sec = max(3.5, (typing_wpm * 5.0) / 60.0)
        self.base_flight = 1.0 / chars_per_sec

    @staticmethod
    def _cubic_bezier(
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        p3: tuple[float, float],
        t: float,
    ) -> tuple[float, float]:
        u = 1.0 - t
        tt = t * t
        uu = u * u
        uuu = uu * u
        ttt = tt * t
        x = uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0]
        y = uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1]
        return x, y

    @staticmethod
    def _min_jerk_progress(tau: float) -> float:
        return tau**3 * (10.0 - 15.0 * tau + 6.0 * tau**2)

    def move_to(self, page, target_x: float, target_y: float) -> None:
        ensure_foreground_focus(page)
        if not SIMULATE_HUMAN_TIMING:
            page.mouse.move(target_x, target_y)
            self.x, self.y = target_x, target_y
            return

        vp = page.viewport_size or {"width": 1280, "height": 900}
        max_w = max(100, vp["width"] - 2)
        max_h = max(100, vp["height"] - 2)

        start = (self.x, self.y)
        end = (max(2.0, min(max_w, target_x)), max(2.0, min(max_h, target_y)))
        dist = math.hypot(end[0] - start[0], end[1] - start[1])
        if dist < 3.0:
            return

        dx = end[0] - start[0]
        dy = end[1] - start[1]
        nx, ny = -dy / dist, dx / dist
        arc_mag = min(70.0, dist * random.uniform(0.06, 0.18)) * random.choice([-1.0, 1.0])

        c1 = (
            start[0] + dx * random.uniform(0.24, 0.38) + nx * arc_mag * random.uniform(0.5, 1.0),
            start[1] + dy * random.uniform(0.24, 0.38) + ny * arc_mag * random.uniform(0.5, 1.0),
        )
        c2 = (
            start[0] + dx * random.uniform(0.62, 0.80) + nx * arc_mag * random.uniform(0.2, 0.5),
            start[1] + dy * random.uniform(0.62, 0.80) + ny * arc_mag * random.uniform(0.2, 0.5),
        )

        steps = max(8, min(20, int(dist / 35.0) + random.randint(4, 7)))
        total_duration = max(0.09, min(0.32, (dist / 2400.0) + random.uniform(0.06, 0.14)))
        step_sleep = total_duration / steps

        for i in range(1, steps + 1):
            tau = i / steps
            t = self._min_jerk_progress(tau)
            px, py = self._cubic_bezier(start, c1, c2, end, t)
            px = max(2.0, min(max_w, px + random.uniform(-0.5, 0.5)))
            py = max(2.0, min(max_h, py + random.uniform(-0.5, 0.5)))
            page.mouse.move(px, py)
            time.sleep(step_sleep * random.uniform(0.8, 1.2))

        self.x, self.y = end

    def click_locator(self, page, loc) -> None:
        ensure_foreground_focus(page)
        loc.scroll_into_view_if_needed(timeout=3000)
        box = loc.bounding_box()
        if box and box["width"] > 0 and box["height"] > 0:
            tx = box["x"] + box["width"] * random.uniform(0.30, 0.70)
            ty = box["y"] + box["height"] * random.uniform(0.30, 0.70)
            self.move_to(page, tx, ty)
            if SIMULATE_HUMAN_TIMING:
                time.sleep(random.uniform(0.03, 0.09))
            page.mouse.down()
            time.sleep(random.uniform(0.035, 0.085))
            page.mouse.up()
        else:
            loc.click(timeout=5000)

    def _press_key_with_dwell(self, page, loc, ch: str) -> None:
        dwell = random.uniform(0.028, 0.068)
        try:
            page.keyboard.down(ch)
            time.sleep(dwell)
            page.keyboard.up(ch)
        except Exception:
            loc.press_sequentially(ch, delay=int(dwell * 1000))

    def type_text(self, page, loc, text: str) -> None:
        self.click_locator(page, loc)
        time.sleep(random.uniform(0.08, 0.18))

        page.keyboard.press("Control+A")
        time.sleep(random.uniform(0.03, 0.08))
        page.keyboard.press("Backspace")
        time.sleep(random.uniform(0.07, 0.15))

        text_str = str(text)
        for i, ch in enumerate(text_str):
            self._press_key_with_dwell(page, loc, ch)
            if SIMULATE_HUMAN_TIMING and i < len(text_str) - 1:
                next_ch = text_str[i + 1]
                digraph = (ch + next_ch).lower()
                flight = random.lognormvariate(math.log(self.base_flight), 0.28)
                if digraph in COMMON_DIGRAPHS:
                    flight *= random.uniform(0.62, 0.78)
                elif next_ch.isupper() or not next_ch.isalnum():
                    flight *= random.uniform(1.15, 1.45)
                time.sleep(max(0.018, min(0.24, flight)))

    def smooth_wheel_scroll(self, page, delta_y: int) -> None:
        ensure_foreground_focus(page)
        direction = 1 if delta_y >= 0 else -1
        remaining = abs(delta_y)
        while remaining > 0:
            chunk = min(remaining, random.randint(95, 180))
            page.mouse.wheel(0, direction * chunk)
            remaining -= chunk
            time.sleep(random.uniform(0.02, 0.055))

