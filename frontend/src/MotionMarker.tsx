import { ViewportPortal } from "@xyflow/react";
import type { MotionFrame } from "./MotionPlayer";

/**
 * The markers of the trace motion, drawn on the canvas: one for each stop of the stage. A disc in the track colour with
 * the digit of its channel, and a second ring for an even channel (the double line). A ring around every node the stage
 * marks, all members of a `one_of` group together. A marker is never the only carrier of a fact: the text line of the
 * stage says the same. It is not part of the figure and takes no pointer event.
 */
export function MotionMarker({ frame }: { frame: MotionFrame | null }) {
  if (!frame) return null;
  const { marks, boxes, channel } = frame;
  return (
    <ViewportPortal>
      <svg className="dn-motion-layer" width="1" height="1" aria-hidden="true" focusable="false">
        {boxes.map((box, i) => (
          <rect key={`r${i}`} className="dn-motion-ring" x={box.x - 3} y={box.y - 3} width={box.w + 6} height={box.h + 6} rx="6" />
        ))}
        {marks.map((at, i) => (
          <g key={`m${i}`} className="dn-motion-marker" data-channel={channel} style={{ transform: `translate(${at.x}px, ${at.y}px) scale(var(--dn-zk, 1))` }}>
            {channel % 2 === 0 ? <circle className="dn-motion-outer" r="12.5" /> : null}
            <circle className="dn-motion-disc" r="9" />
            <text className="dn-motion-digit" textAnchor="middle" dominantBaseline="central" y="0.5">
              {channel}
            </text>
          </g>
        ))}
      </svg>
    </ViewportPortal>
  );
}
