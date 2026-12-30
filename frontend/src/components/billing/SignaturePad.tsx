"use client";

import { useEffect, useId, useRef, type PointerEvent } from "react";
import { Button } from "@/components/ui/button";

export function SignaturePad({ value, onChange, disabled }: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const label = useId();
  const canvas = useRef<HTMLCanvasElement>(null);
  const pointer = useRef<number | null>(null);
  const last = useRef({ x: 0, y: 0 });
  const moved = useRef(false);
  const shown = useRef("");

  useEffect(() => {
    const field = canvas.current;
    if (!field || shown.current === value) return;
    const context = field.getContext("2d");
    context?.clearRect(0, 0, field.width, field.height);
    shown.current = value;
    if (value) {
      const image = new Image();
      image.onload = () => context?.drawImage(image, 0, 0);
      image.src = "data:image/png;base64," + value;
      return () => { image.onload = null; };
    }
  }, [value]);

  function point(event: PointerEvent<HTMLCanvasElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    return {
      x: (event.clientX - bounds.left) * event.currentTarget.width / bounds.width,
      y: (event.clientY - bounds.top) * event.currentTarget.height / bounds.height,
    };
  }

  function start(event: PointerEvent<HTMLCanvasElement>) {
    if (disabled || pointer.current !== null || event.button !== 0) return;
    pointer.current = event.pointerId;
    moved.current = false;
    last.current = point(event);
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function draw(event: PointerEvent<HTMLCanvasElement>) {
    if (disabled || pointer.current !== event.pointerId) return;
    const context = event.currentTarget.getContext("2d");
    if (!context) return;
    const next = point(event);
    context.lineWidth = 5;
    context.lineCap = "round";
    context.strokeStyle = "#182033";
    context.beginPath();
    context.moveTo(last.current.x, last.current.y);
    context.lineTo(next.x, next.y);
    context.stroke();
    last.current = next;
    moved.current = true;
  }

  function finish(event: PointerEvent<HTMLCanvasElement>) {
    if (pointer.current !== event.pointerId) return;
    pointer.current = null;
    if (moved.current) {
      shown.current = event.currentTarget.toDataURL("image/png").split(",")[1];
      onChange(shown.current);
    }
  }

  return (
    <div className="mt-6 w-full space-y-2 text-left">
      <p id={label} className="text-sm font-medium">Signature manuscrite</p>
      <canvas
        ref={canvas}
        width={1000}
        height={420}
        aria-labelledby={label}
        className="block aspect-[10/4.2] min-h-36 w-full touch-none rounded-xl border border-primary/30 bg-white"
        onPointerDown={start}
        onPointerMove={draw}
        onLostPointerCapture={finish}
      />
      <Button type="button" variant="ghost" size="sm" onClick={() => onChange("")} disabled={disabled || !value}>
        Effacer le tracé
      </Button>
    </div>
  );
}
