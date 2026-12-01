"""Dependency-light renderers for reviewed campaign creatives."""
import io
import textwrap
from xml.sax.saxutils import escape

from .validation import validate_concept, validate_copy


class PillowRenderer:
    filename = 'creative.png'

    def render(self, concept, copy):
        from PIL import Image, ImageDraw, ImageFont

        concept, copy = validate_concept(concept), validate_copy(copy)
        background = concept['palette'][0]
        rgb = tuple(int(background[i:i + 2], 16) for i in (1, 3, 5))
        foreground = '#000000' if sum(rgb[i] * w for i, w in enumerate((0.299, 0.587, 0.114))) > 150 else '#ffffff'
        image = Image.new('RGB', (1080, 1080), background)
        draw = ImageDraw.Draw(image)

        def font(size):
            try:
                return ImageFont.truetype('arial.ttf', size)
            except OSError:
                return ImageFont.load_default()

        draw.text((72, 86), concept['brand'][:90], font=font(34), fill=foreground)
        draw.multiline_text((72, 300), textwrap.fill(copy['headline'][:180], 24), font=font(68), fill=foreground, spacing=12)
        draw.rounded_rectangle((72, 850, 520, 940), radius=24, fill=concept['palette'][1] if len(concept['palette']) > 1 else foreground)
        draw.text((100, 872), copy['cta'][:55], font=font(30), fill=background)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return output.getvalue()


class SVGRenderer:
    """Deterministic, responsive, editable SVG with three reusable compositions."""
    filename = 'creative.svg'
    templates = ('editorial', 'analytics', 'spotlight')

    @staticmethod
    def _mix(color, other, amount):
        a = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(other[i:i + 2], 16) for i in (1, 3, 5))
        values = tuple(round(x * (1 - amount) + y * amount) for x, y in zip(a, b))
        return '#' + ''.join(f'{part:02x}' for part in values)

    @staticmethod
    def _ink(color):
        rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        luminance = sum(value * weight for value, weight in zip(rgb, (0.299, 0.587, 0.114)))
        return '#111827' if luminance > 150 else '#ffffff'

    @staticmethod
    def _fit_lines(value, width, preferred_size, minimum_size, max_lines):
        value = ' '.join(value.split())
        size = preferred_size
        while size > minimum_size:
            lines = textwrap.wrap(value, width=max(1, int(width / (size * 0.56))), break_long_words=True, break_on_hyphens=True)
            if len(lines) <= max_lines:
                break
            size -= 2
        lines = textwrap.wrap(value, width=max(1, int(width / (size * 0.56))), break_long_words=True, break_on_hyphens=True)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            last = lines[-1].rstrip(' .,:;-')
            lines[-1] = (last[:-1] if len(last) > 1 else last) + '…'
        return lines or [''], size

    @classmethod
    def _text(cls, value, x, y, width, preferred_size, min_size, max_lines, fill, weight=600, line_height=1.12, letter_spacing=0):
        lines, size = cls._fit_lines(value, width, preferred_size, min_size, max_lines)
        spans = ''.join(f'<tspan x="{x}" dy="{0 if index == 0 else size * line_height:.1f}">{escape(line)}</tspan>' for index, line in enumerate(lines))
        return f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" font-weight="{weight}" letter-spacing="{letter_spacing}">{spans}</text>', size * line_height * len(lines)

    @staticmethod
    def _chart(x, y, accent, secondary, compact=False):
        width, height = (360, 225) if compact else (840, 270)
        # An intentionally non-directional abstract rhythm avoids implying real performance data.
        bars = [0.48, 0.67, 0.54, 0.72, 0.43, 0.62, 0.50]
        bar_width = 18 if compact else 42
        gap = (width - 2 * 24 - len(bars) * bar_width) / (len(bars) - 1)
        bottom = height - 30
        marks = ''.join(f'<line x1="24" y1="{line_y}" x2="{width - 24}" y2="{line_y}" stroke="{secondary}" stroke-opacity=".12"/>' for line_y in (55, 105, 155, 205))
        bars_svg = ''.join(f'<rect x="{24 + index * (bar_width + gap):.1f}" y="{bottom - fraction * (height - 72):.1f}" width="{bar_width}" height="{fraction * (height - 72):.1f}" rx="{bar_width / 2}" fill="{accent}" opacity="{0.36 + index * 0.075:.2f}"/>' for index, fraction in enumerate(bars))
        points = ' '.join(f'{24 + index * (width - 48) / 6:.1f},{bottom - fraction * (height - 72) - 10:.1f}' for index, fraction in enumerate(bars))
        circles = ''.join(f'<circle cx="{points.split()[index].split(",")[0]}" cy="{points.split()[index].split(",")[1]}" r="5" fill="{secondary}"/>' for index in (2, 4, 6))
        return f'<g transform="translate({x} {y})"><rect width="{width}" height="{height}" rx="26" fill="#ffffff" fill-opacity=".07" stroke="#ffffff" stroke-opacity=".15"/>{marks}{bars_svg}<polyline points="{points}" fill="none" stroke="{secondary}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>{circles}</g>'

    @staticmethod
    def _creator_scene(x, y, accent, secondary):
        """Generic creator silhouette paired with abstract, unlabeled analytics marks."""
        bars = ''.join(f'<rect x="{205 + index * 17}" y="{163 - height}" width="10" height="{height}" rx="5" fill="{accent}" opacity="{0.48 + index * 0.06:.2f}"/>' for index, height in enumerate((31, 52, 40, 61, 36, 49)))
        return (
            f'<g transform="translate({x} {y})"><rect width="360" height="225" rx="26" fill="#ffffff" fill-opacity=".07" stroke="#ffffff" stroke-opacity=".15"/>'
            '<rect x="18" y="18" width="142" height="189" rx="18" fill="#07101d" fill-opacity=".32" stroke="#ffffff" stroke-opacity=".10"/>'
            f'<circle cx="88" cy="72" r="23" fill="{secondary}"/><path d="M43 168c4-39 20-62 45-62s41 23 45 62v16H43z" fill="{accent}" opacity=".88"/>'
            f'<rect x="112" y="108" width="26" height="45" rx="6" fill="{secondary}"/><circle cx="125" cy="119" r="5" fill="{accent}"/>'
            f'<rect x="183" y="44" width="146" height="106" rx="15" fill="#ffffff" fill-opacity=".045" stroke="{secondary}" stroke-opacity=".18"/>'
            f'<path d="M199 126h115M199 101h115M199 76h115" stroke="{secondary}" stroke-opacity=".12"/>{bars}'
            f'<path d="M203 182h111" stroke="{secondary}" stroke-opacity=".28" stroke-width="3" stroke-linecap="round"/><circle cx="203" cy="182" r="5" fill="{accent}"/><circle cx="314" cy="182" r="5" fill="{accent}"/></g>'
        )

    def render(self, concept, copy, template=None):
        concept, copy = validate_concept(concept), validate_copy(copy)
        if template is None:
            layout = concept['layout'].lower()
            template = next((name for name in self.templates if name in layout), None)
            if template is None:
                template = 'analytics' if any(term in layout for term in ('dashboard', 'split', 'analytic')) else 'editorial'
        if template not in self.templates:
            raise ValueError('Unknown creative template')

        bg = concept['palette'][0]
        accent = concept['palette'][1] if len(concept['palette']) > 1 else '#FFB347'
        foreground = self._ink(bg)
        cta_ink = self._ink(accent)
        muted = self._mix(foreground, bg, 0.28)
        deep = self._mix(bg, '#070B13', 0.34)
        secondary = '#ffffff' if foreground == '#101623' else '#F5C16C'
        title = escape(concept['brand'] + ' — ' + concept['headline'])
        description = escape(f"Art direction: {concept['layout']}. Tone: {concept['tone']}. {concept['rationale']} Campaign call to action: {copy['cta']}")
        svg = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1080" viewBox="0 0 1080 1080" preserveAspectRatio="xMidYMid meet" role="img" aria-labelledby="creative-title creative-desc">',
            f'<title id="creative-title">{title}</title><desc id="creative-desc">{description}</desc>',
            f'<defs><linearGradient id="canvas" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{bg}"/><stop offset="1" stop-color="{deep}"/></linearGradient><linearGradient id="accent" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{accent}"/><stop offset="1" stop-color="{self._mix(accent, secondary, 0.32)}"/></linearGradient><radialGradient id="glow"><stop stop-color="{accent}" stop-opacity=".24"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient></defs>',
            '<rect width="1080" height="1080" fill="url(#canvas)"/>',
            '<circle cx="950" cy="100" r="330" fill="url(#glow)"/>',
            f'<rect x="0" y="0" width="1080" height="10" fill="url(#accent)"/>',
            f'<rect x="68" y="62" width="42" height="42" rx="14" fill="url(#accent)"/><path d="M79 84h7l5-9 6 18 5-9h5" fill="none" stroke="{bg}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
        ]
        brand, _ = self._text(concept['brand'], 128, 92, 825, 30, 18, 1, foreground, 700, letter_spacing=0.3)
        svg.append(brand)
        svg.append(f'<text x="72" y="154" fill="{muted}" font-size="14" font-weight="700" letter-spacing="2.4">CAMPAIGN CONCEPT</text>')

        if template == 'editorial':
            svg.append('<path d="M70 197h270" stroke="url(#accent)" stroke-width="4" stroke-linecap="round"/>')
            headline, height = self._text(concept['headline'], 72, 278, 520, 76, 38, 4, foreground, 760, 1.04, -1.5)
            svg.append(headline)
            svg.append(f'<text x="74" y="{min(660, 320 + height):.1f}" fill="{muted}" font-size="16" letter-spacing="1.4">{escape(concept["tone"].upper())}</text>')
            svg.append(self._creator_scene(650, 260, accent, secondary))
            svg.append(f'<circle cx="830" cy="610" r="132" fill="url(#glow)"/>')
            cta_y = max(745, min(820, 370 + height))
        elif template == 'analytics':
            headline, _ = self._text(concept['headline'], 74, 250, 520, 72, 38, 3, foreground, 760, 1.05, -1.2)
            svg.append(headline)
            svg.append(f'<text x="78" y="492" fill="{muted}" font-size="16" letter-spacing="1.4">{escape(concept["tone"].upper())} · {escape(concept["brand"].upper())}</text>')
            svg.append(self._creator_scene(646, 226, accent, secondary))
            svg.append(self._chart(74, 560, accent, secondary, compact=True))
            cta_y = 892
        else:
            svg.append(f'<circle cx="780" cy="535" r="345" fill="url(#glow)"/><circle cx="780" cy="535" r="255" fill="none" stroke="{accent}" stroke-opacity=".32" stroke-width="2"/><circle cx="780" cy="535" r="205" fill="none" stroke="{secondary}" stroke-opacity=".2" stroke-width="2"/>')
            headline, height = self._text(concept['headline'], 74, 318, 590, 78, 40, 4, foreground, 760, 1.04, -1.6)
            svg.append(headline)
            svg.append(self._creator_scene(570, 570, accent, secondary))
            cta_y = max(750, min(825, 390 + height))

        cta_width = min(600, max(310, len(copy['cta']) * 17 + 78))
        svg.append(f'<rect x="72" y="{cta_y}" width="{cta_width}" height="76" rx="22" fill="url(#accent)"/>')
        cta, _ = self._text(copy['cta'], 98, cta_y + 47, cta_width - 82, 26, 17, 1, cta_ink, 750)
        svg.append(cta)
        svg.append(f'<path d="M{72 + cta_width - 54} {cta_y + 31}l12 8-12 8" fill="none" stroke="{cta_ink}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
        svg.append(f'<text x="74" y="1010" fill="{muted}" font-size="14" letter-spacing="1.2">{escape(concept["brand"])}</text><rect x="72" y="1032" width="936" height="2" fill="{foreground}" opacity=".14"/><rect x="72" y="1032" width="180" height="2" fill="url(#accent)"/>')
        svg.append('</svg>')
        return ''.join(svg).encode('utf-8')
