(() => {
  const canvas = document.getElementById("art-canvas");
  if (!canvas) return;

  const context = canvas.getContext("2d");
  const stoneTexture = new Image();
  const textInput = document.getElementById("art-text");
  const styleInput = document.getElementById("art-style");
  const wearInput = document.getElementById("art-wear");
  const wearValue = document.getElementById("art-wear-value");
  const dirtInput = document.getElementById("art-dirt");
  const dirtValue = document.getElementById("art-dirt-value");
  const renderButton = document.getElementById("render-art");
  const downloadButton = document.getElementById("download-art");
  const status = document.getElementById("art-status");
  const width = canvas.width;
  const height = canvas.height;
  stoneTexture.addEventListener("load", () => {
    if (styleInput.value === "stone") renderArtwork();
  });
  stoneTexture.src = canvas.dataset.stoneTexture;

  function seededRandom(seed) {
    let value = seed >>> 0;
    return () => {
      value = (value * 1664525 + 1013904223) >>> 0;
      return value / 4294967296;
    };
  }

  function drawVignette(inner, outer) {
    const gradient = context.createRadialGradient(
      width * 0.5, height * 0.48, height * 0.12,
      width * 0.5, height * 0.5, width * 0.72,
    );
    gradient.addColorStop(0, inner);
    gradient.addColorStop(1, outer);
    context.fillStyle = gradient;
    context.fillRect(0, 0, width, height);
  }

  function drawTexture(style) {
    const random = seededRandom(style === "parchment" ? 48291 : style === "glow" ? 8723 : 4317);

    if (style === "parchment") {
      const paper = context.createLinearGradient(0, 0, width, height);
      paper.addColorStop(0, "#e9d2a7");
      paper.addColorStop(0.48, "#f4e6c4");
      paper.addColorStop(1, "#d8bb88");
      context.fillStyle = paper;
      context.fillRect(0, 0, width, height);
      drawVignette("rgba(255,248,223,.18)", "rgba(101,62,27,.35)");
      for (let index = 0; index < 2200; index += 1) {
        const shade = random() > 0.55 ? "91,61,35" : "255,249,225";
        context.fillStyle = `rgba(${shade},${0.025 + random() * 0.09})`;
        const size = 1 + random() * 3;
        context.fillRect(random() * width, random() * height, size, size);
      }
      context.strokeStyle = "rgba(111,71,39,.55)";
      context.lineWidth = 3;
      context.strokeRect(33, 33, width - 66, height - 66);
      context.strokeStyle = "rgba(111,71,39,.28)";
      context.lineWidth = 1;
      context.strokeRect(44, 44, width - 88, height - 88);
      return;
    }

    if (style === "glow") {
      const night = context.createLinearGradient(0, 0, width, height);
      night.addColorStop(0, "#111626");
      night.addColorStop(0.52, "#202239");
      night.addColorStop(1, "#080e18");
      context.fillStyle = night;
      context.fillRect(0, 0, width, height);
      drawVignette("rgba(38,49,73,.2)", "rgba(2,6,15,.63)");
      for (let index = 0; index < 170; index += 1) {
        const radius = 1 + random() * 2.4;
        context.beginPath();
        context.arc(random() * width, random() * height, radius, 0, Math.PI * 2);
        context.fillStyle = `rgba(155,222,255,${0.12 + random() * 0.5})`;
        context.fill();
      }
      context.strokeStyle = "rgba(91,211,231,.24)";
      context.lineWidth = 2;
      context.beginPath();
      context.ellipse(width / 2, height / 2, 500, 260, -0.12, 0, Math.PI * 2);
      context.stroke();
      return;
    }

    if (stoneTexture.complete && stoneTexture.naturalWidth) {
      const scale = Math.max(width / stoneTexture.naturalWidth, height / stoneTexture.naturalHeight);
      const cropWidth = width / scale;
      const cropHeight = height / scale;
      context.drawImage(
        stoneTexture,
        (stoneTexture.naturalWidth - cropWidth) / 2,
        (stoneTexture.naturalHeight - cropHeight) / 2,
        cropWidth,
        cropHeight,
        0,
        0,
        width,
        height,
      );
    } else {
      const stone = context.createLinearGradient(0, 0, width, height);
      stone.addColorStop(0, "#807e74");
      stone.addColorStop(0.42, "#565b57");
      stone.addColorStop(1, "#303837");
      context.fillStyle = stone;
      context.fillRect(0, 0, width, height);
    }
    context.fillStyle = "rgba(18,23,21,.22)";
    context.fillRect(0, 0, width, height);
    drawVignette("rgba(204,197,174,.03)", "rgba(8,13,12,.4)");
    for (let index = 0; index < 900; index += 1) {
      const shade = random() > 0.5 ? "238,230,209" : "14,19,18";
      context.fillStyle = `rgba(${shade},${0.018 + random() * 0.06})`;
      const size = 1 + random() * 3;
      context.fillRect(random() * width, random() * height, size, size);
    }
    for (let index = 0; index < 8; index += 1) {
      const x = random() * width;
      const y = random() * height;
      context.beginPath();
      context.moveTo(x, y);
      context.lineTo(x + (random() - 0.5) * 65, y + 25 + random() * 70);
      context.lineTo(x + (random() - 0.5) * 105, y + 75 + random() * 115);
      context.strokeStyle = "rgba(15,20,19,.18)";
      context.lineWidth = 1 + random() * 2;
      context.stroke();
    }
  }

  function wrapText(text, maxWidth) {
    const lines = [];
    const paragraphs = text.replace(/\r/g, "").split("\n");
    for (const paragraph of paragraphs) {
      const words = paragraph.trim().split(/\s+/).filter(Boolean);
      if (!words.length) {
        lines.push("");
        continue;
      }
      let line = "";
      for (const word of words) {
        if (context.measureText(word).width > maxWidth) {
          if (line) lines.push(line);
          let chunk = "";
          for (const character of word) {
            const candidate = chunk + character;
            if (chunk && context.measureText(candidate).width > maxWidth) {
              lines.push(chunk);
              chunk = character;
            } else {
              chunk = candidate;
            }
          }
          line = chunk;
          continue;
        }
        const candidate = line ? `${line} ${word}` : word;
        if (!line || context.measureText(candidate).width <= maxWidth) {
          line = candidate;
        } else {
          lines.push(line);
          line = word;
        }
      }
      if (line) lines.push(line);
    }
    return lines;
  }

  function drawFrame(style) {
    context.lineWidth = 2;
    context.strokeStyle = style === "parchment"
      ? "rgba(102,64,33,.55)"
      : style === "glow"
        ? "rgba(91,211,231,.3)"
        : "rgba(228,224,206,.24)";
    context.strokeRect(25, 25, width - 50, height - 50);
    context.lineWidth = 1;
    context.strokeRect(36, 36, width - 72, height - 72);
  }

  function textMaskForLines(lines, fontSize, startY, lineHeight) {
    const mask = document.createElement("canvas");
    mask.width = width;
    mask.height = height;
    const maskContext = mask.getContext("2d");
    maskContext.font = `${fontSize}px "Faeric Runes", Georgia, serif`;
    maskContext.textAlign = "center";
    maskContext.textBaseline = "middle";
    maskContext.fillStyle = "#fff";
    lines.forEach((line, index) => {
      maskContext.fillText(line, width / 2, startY + index * lineHeight);
    });
    return mask;
  }

  function roughenTextMask(mask, amount, seed) {
    if (amount <= 0) return { mask, chips: null };

    const maskContext = mask.getContext("2d");
    const pixels = maskContext.getImageData(0, 0, width, height);
    const edgePixels = [];
    const alphaAt = (x, y) => pixels.data[(y * width + x) * 4 + 3];

    for (let y = 1; y < height - 1; y += 1) {
      for (let x = 1; x < width - 1; x += 1) {
        if (alphaAt(x, y) < 96) continue;
        if (
          alphaAt(x - 1, y) < 96 || alphaAt(x + 1, y) < 96 ||
          alphaAt(x, y - 1) < 96 || alphaAt(x, y + 1) < 96
        ) {
          edgePixels.push(y * width + x);
        }
      }
    }

    if (!edgePixels.length) return { mask, chips: null };
    const random = seededRandom(seed + Math.round(amount * 1009));
    const chips = document.createElement("canvas");
    chips.width = width;
    chips.height = height;
    const chipContext = chips.getContext("2d");
    const chipCount = Math.min(900, Math.round(edgePixels.length * 0.024 * amount));

    for (let index = 0; index < chipCount; index += 1) {
      const edgeIndex = edgePixels[Math.floor(random() * edgePixels.length)];
      const x = edgeIndex % width;
      const y = Math.floor(edgeIndex / width);
      const radius = 0.7 + random() * (0.8 + amount * 1.55);
      const points = 4 + Math.floor(random() * 4);
      const rotation = random() * Math.PI * 2;
      chipContext.beginPath();
      for (let point = 0; point < points; point += 1) {
        const angle = rotation + (point / points) * Math.PI * 2;
        const reach = radius * (0.45 + random() * 0.8);
        const px = x + Math.cos(angle) * reach;
        const py = y + Math.sin(angle) * reach;
        if (point === 0) chipContext.moveTo(px, py);
        else chipContext.lineTo(px, py);
      }
      chipContext.closePath();
      chipContext.fill();
    }

    maskContext.globalCompositeOperation = "destination-out";
    maskContext.drawImage(chips, 0, 0);
    maskContext.globalCompositeOperation = "source-over";
    return { mask, chips };
  }

  function expandedTextMask(sourceMask, borderWidth) {
    const expanded = document.createElement("canvas");
    expanded.width = width;
    expanded.height = height;
    const expandedContext = expanded.getContext("2d");
    expandedContext.drawImage(sourceMask, 0, 0);

    // Dilate the rune shape; the same chip mask is cut from the expansion
    // afterward so the depression rim follows each broken edge.
    const radius = borderWidth / 2;
    const steps = Math.max(12, Math.ceil((Math.PI * 2 * radius) / 1.3));
    for (let step = 0; step < steps; step += 1) {
      const angle = (step / steps) * Math.PI * 2;
      expandedContext.drawImage(
        sourceMask,
        Math.cos(angle) * radius,
        Math.sin(angle) * radius,
      );
    }
    return expanded;
  }

  function drawDepressionRim(mask, expandedMask) {
    const rimMask = document.createElement("canvas");
    rimMask.width = width;
    rimMask.height = height;
    const rimContext = rimMask.getContext("2d");
    rimContext.drawImage(expandedMask, 0, 0);
    rimContext.globalCompositeOperation = "destination-out";
    rimContext.drawImage(mask, 0, 0);

    // Build the shading on a transparent layer, then multiply it over the
    // rock. This keeps the stone grain visible and softens the rim into it.
    const shading = document.createElement("canvas");
    shading.width = width;
    shading.height = height;
    const shadingContext = shading.getContext("2d");
    shadingContext.fillStyle = "rgba(22,27,24,.72)";
    shadingContext.fillRect(0, 0, width, height);
    shadingContext.globalCompositeOperation = "destination-in";
    shadingContext.drawImage(rimMask, 0, 0);

    context.save();
    context.globalCompositeOperation = "multiply";
    context.globalAlpha = 0.46;
    context.filter = "blur(2px)";
    context.drawImage(shading, 0, 0);
    context.restore();

    context.save();
    context.globalCompositeOperation = "multiply";
    context.globalAlpha = 0.3;
    context.drawImage(shading, 0, 0);
    context.restore();
  }

  function drawWeathering(amount) {
    if (amount <= 0) return;
    const marks = document.createElement("canvas");
    marks.width = width;
    marks.height = height;
    const marksContext = marks.getContext("2d");
    const random = seededRandom(8317);

    for (let count = 0; count < Math.round(1800 * amount); count += 1) {
      const pale = random() > 0.8;
      marksContext.fillStyle = pale
        ? `rgba(226,216,192,${0.12 + random() * 0.25})`
        : `rgba(17,19,17,${0.18 + random() * 0.38})`;
      const radius = 0.5 + random() * (1.5 + amount * 1.1);
      marksContext.beginPath();
      marksContext.ellipse(
        random() * width,
        random() * height,
        radius,
        0.5 + random() * radius,
        random() * Math.PI,
        0,
        Math.PI * 2,
      );
      marksContext.fill();
    }

    marksContext.lineCap = "round";
    for (let count = 0; count < Math.round(120 * amount); count += 1) {
      const x = random() * width;
      const y = random() * height;
      const length = 5 + random() * (16 + amount * 18);
      marksContext.beginPath();
      marksContext.moveTo(x, y);
      marksContext.lineTo(x + (random() - 0.5) * length, y + (random() - 0.5) * length);
      marksContext.strokeStyle = random() > 0.76
        ? "rgba(226,216,192,.48)"
        : "rgba(15,18,16,.7)";
      marksContext.lineWidth = 0.7 + random() * (0.8 + amount * 0.6);
      marksContext.stroke();
    }

    context.save();
    context.globalCompositeOperation = "multiply";
    context.globalAlpha = Math.min(0.92, 0.36 + amount * 0.2);
    context.drawImage(marks, 0, 0);
    context.restore();

    // A faint screen pass lets pale scuffs read as worn stone instead of ink.
    context.save();
    context.globalCompositeOperation = "screen";
    context.globalAlpha = Math.min(0.28, amount * 0.07);
    context.drawImage(marks, 0, 0);
    context.restore();
  }

  function drawCarvedEdge(mask, offsetX, offsetY, color, opacity) {
    const edge = document.createElement("canvas");
    edge.width = width;
    edge.height = height;
    const edgeContext = edge.getContext("2d");
    edgeContext.drawImage(mask, 0, 0);
    edgeContext.globalCompositeOperation = "destination-out";
    edgeContext.drawImage(mask, offsetX, offsetY);
    edgeContext.globalCompositeOperation = "source-in";
    edgeContext.globalAlpha = opacity;
    edgeContext.fillStyle = color;
    edgeContext.fillRect(0, 0, width, height);
    context.drawImage(edge, 0, 0);
  }

  function drawStoneEngraving(lines, fontSize, startY, lineHeight, smudgeAmount) {
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.font = `${fontSize}px "Faeric Runes", Georgia, serif`;

    const textSeed = lines.join("").split("").reduce(
      (seed, character) => (seed * 31 + character.charCodeAt(0)) >>> 0,
      17,
    );
    const originalMask = textMaskForLines(lines, fontSize, startY, lineHeight);
    const roughened = roughenTextMask(originalMask, smudgeAmount, textSeed);
    const mask = roughened.mask;
    const expandedMask = expandedTextMask(originalMask, Math.max(5, fontSize * 0.14));
    if (roughened.chips) {
      const expandedContext = expandedMask.getContext("2d");
      expandedContext.globalCompositeOperation = "destination-out";
      expandedContext.drawImage(roughened.chips, 0, 0);
      expandedContext.globalCompositeOperation = "source-over";
    }

    if (smudgeAmount > 0) {
      const smudge = document.createElement("canvas");
      smudge.width = width;
      smudge.height = height;
      const smudgeContext = smudge.getContext("2d");
      smudgeContext.fillStyle = "#101513";
      smudgeContext.fillRect(0, 0, width, height);
      smudgeContext.globalCompositeOperation = "destination-in";
      smudgeContext.drawImage(expandedMask, 0, 0);
      context.save();
      context.globalCompositeOperation = "multiply";
      context.globalAlpha = 0.24 + smudgeAmount * 0.1;
      context.filter = `blur(${(smudgeAmount * 2.8).toFixed(1)}px)`;
      context.drawImage(smudge, 0, 0);
      context.restore();
    }

    drawDepressionRim(mask, expandedMask);

    const cavity = document.createElement("canvas");
    cavity.width = width;
    cavity.height = height;
    const cavityContext = cavity.getContext("2d");
    const fill = cavityContext.createLinearGradient(0, height * 0.2, 0, height * 0.8);
    fill.addColorStop(0, "#111715");
    fill.addColorStop(0.48, "#252b28");
    fill.addColorStop(1, "#55594f");
    cavityContext.fillStyle = fill;
    cavityContext.fillRect(0, 0, width, height);
    cavityContext.globalCompositeOperation = "destination-in";
    cavityContext.drawImage(mask, 0, 0);
    context.drawImage(cavity, 0, 0);

    // Restrict both bevels to the rune shapes: darken the upper-left wall and
    // avoid a bright outline that makes the cuts look raised.
    drawCarvedEdge(mask, 2, 2, "#090e0c", 0.75);
  }

  function drawRuneLines(lines, fontSize, style, smudgeAmount) {
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.font = `${fontSize}px "Faeric Runes", Georgia, serif`;
    const lineHeight = fontSize * 1.48;
    const startY = height / 2 - ((lines.length - 1) * lineHeight) / 2;

    if (style === "stone") {
      drawStoneEngraving(lines, fontSize, startY, lineHeight, smudgeAmount);
      return;
    }

    lines.forEach((line, index) => {
      const y = startY + index * lineHeight;
      if (style === "glow") {
        context.save();
        context.shadowColor = "#67f4ee";
        context.shadowBlur = 34;
        context.fillStyle = "rgba(43,233,225,.9)";
        context.fillText(line, width / 2, y);
        context.shadowBlur = 12;
        context.fillStyle = "#d8fff4";
        context.fillText(line, width / 2, y);
        context.restore();
      } else if (style === "parchment") {
        context.save();
        context.shadowColor = "rgba(63,37,20,.24)";
        context.shadowBlur = 3;
        context.shadowOffsetX = 1;
        context.shadowOffsetY = 2;
        context.fillStyle = "#382519";
        context.fillText(line, width / 2, y);
        context.restore();
      }
    });
  }

  function updateWearControl() {
    wearInput.disabled = styleInput.value !== "stone";
    dirtInput.disabled = styleInput.value !== "stone";
    wearValue.value = Number(wearInput.value).toFixed(1);
    wearValue.textContent = wearValue.value;
    dirtValue.value = Number(dirtInput.value).toFixed(1);
    dirtValue.textContent = dirtValue.value;
  }

  async function renderArtwork() {
    const text = textInput.value.trim();
    const style = styleInput.value;
    drawTexture(style);
    drawFrame(style);

    if (!text) {
      if (style === "stone") drawWeathering(Number(dirtInput.value));
      downloadButton.disabled = true;
      status.textContent = "Enter Faeric text to render an image.";
      return;
    }

    status.textContent = "Rendering…";
    await document.fonts.load('72px "Faeric Runes"', text);
    let fontSize = 88;
    let lines = [];
    while (fontSize >= 20) {
      context.font = `${fontSize}px "Faeric Runes", Georgia, serif`;
      lines = wrapText(text, width - 190);
      if (lines.length * fontSize * 1.48 <= height - 180) break;
      fontSize -= 4;
    }
    drawRuneLines(lines, fontSize, style, Number(wearInput.value));
    if (style === "stone") drawWeathering(Number(dirtInput.value));
    downloadButton.disabled = false;
    status.textContent = `Rendered ${lines.length} line${lines.length === 1 ? "" : "s"} in ${styleInput.selectedOptions[0].text}.`;
  }

  renderButton.addEventListener("click", renderArtwork);
  styleInput.addEventListener("change", () => {
    updateWearControl();
    renderArtwork();
  });
  wearInput.addEventListener("input", () => {
    updateWearControl();
    renderArtwork();
  });
  dirtInput.addEventListener("input", () => {
    updateWearControl();
    renderArtwork();
  });
  downloadButton.addEventListener("click", () => {
    canvas.toBlob((blob) => {
      if (!blob) {
        status.textContent = "The image could not be created. Try rendering it again.";
        return;
      }
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `faeric-${styleInput.value}.png`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    }, "image/png");
  });

  updateWearControl();
  if (textInput.value.trim()) renderArtwork();
  else {
    drawTexture(styleInput.value);
    drawFrame(styleInput.value);
  }
})();
