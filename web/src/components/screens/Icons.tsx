import React, { useId } from "react";

interface IconProps {
  size?: number;
  className?: string;
}

const baseProps = (size: number, className?: string) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true as const,
  className,
});

export const SaathiMark: React.FC<IconProps> = ({ size = 24, className }) => {
  const uid = useId();
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      className={`saathi-pebble-logo ${className ?? ""}`.trim()}
    >
      <defs>
        <linearGradient id={`${uid}-bg`} x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#14736F" />
          <stop offset="52%" stopColor="#0E5A58" />
          <stop offset="100%" stopColor="#083635" />
        </linearGradient>
        <linearGradient id={`${uid}-sheen`} x1="16" y1="6" x2="46" y2="34" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.34" />
          <stop offset="50%" stopColor="#66C7BF" stopOpacity="0.16" />
          <stop offset="100%" stopColor="#2AA89B" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={`${uid}-gloss`} x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0" />
          <stop offset="50%" stopColor="#FFFFFF" stopOpacity="0.42" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
        </linearGradient>
        <clipPath id={`${uid}-tile-clip`}>
          <rect x="4" y="4" width="56" height="56" rx="18" />
        </clipPath>
        <linearGradient id={`${uid}-ribbon`} x1="18" y1="16" x2="46" y2="48" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FFFFFF" />
          <stop offset="100%" stopColor="#DDF4F1" />
        </linearGradient>
        <radialGradient id={`${uid}-amber`} cx="35%" cy="35%" r="65%">
          <stop offset="0%" stopColor="#FDE68A" />
          <stop offset="60%" stopColor="#F5B041" />
          <stop offset="100%" stopColor="#D97706" />
        </radialGradient>
      </defs>
      <rect x="4" y="4" width="56" height="56" rx="18" fill={`url(#${uid}-bg)`} />
      <rect
        x="5"
        y="5"
        width="54"
        height="54"
        rx="17"
        fill={`url(#${uid}-sheen)`}
        stroke="#66C7BF"
        strokeOpacity="0.45"
        strokeWidth="1.2"
      />
      <g clipPath={`url(#${uid}-tile-clip)`}>
        <rect className="pebble-sheen" x="-26" y="0" width="22" height="64" fill={`url(#${uid}-gloss)`} />
      </g>
      <path
        className="pebble-echo"
        d="M18 39C21 43 27 45 32 45C40 45 45 40 45 34"
        fill="none"
        stroke="#2AA89B"
        strokeOpacity="0.45"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <path
        className="pebble-ribbon"
        d="M40.5 19.5C37.2 16.5 31.2 15.6 26.2 17.8C21.2 20 19.8 25.4 23.6 28.9C27.2 32.2 36.8 31.2 40.4 34.8C44.2 38.6 42.4 44.6 36.8 47C31.2 49.4 24.4 47.8 20.8 43.8"
        fill="none"
        stroke={`url(#${uid}-ribbon)`}
        strokeWidth="6.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle className="pebble-amber-halo" cx="44.2" cy="19.5" r="8.2" fill="#F5B041" fillOpacity="0.26" />
      <circle className="pebble-amber-dot" cx="44.2" cy="19.5" r="4.8" fill={`url(#${uid}-amber)`} />
      <circle className="pebble-amber-glint" cx="42.8" cy="18.1" r="1.4" fill="#FFFFFF" fillOpacity="0.78" />
    </svg>
  );
};

export const MicIcon: React.FC<IconProps> = ({ size = 22, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" fillOpacity="0.16" />
    <path d="M5 11a7 7 0 0 0 14 0" />
    <path d="M12 18v3" />
    <path d="M8.5 21h7" />
  </svg>
);

export const ShieldIcon: React.FC<IconProps> = ({ size = 22, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z" fill="currentColor" fillOpacity="0.12" />
    <path d="M9 12l2 2 4-4" />
  </svg>
);

export const GlobeIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M3 12h18" />
    <path d="M12 3a14 14 0 0 1 0 18" />
    <path d="M12 3a14 14 0 0 0 0 18" />
  </svg>
);

export const SettingsIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
  </svg>
);

export const SpeakerIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor" fillOpacity="0.14" />
    <path d="M15.5 8.5a5 5 0 0 1 0 7" />
    <path d="M18.8 5.5a9.5 9.5 0 0 1 0 13" />
  </svg>
);

export const WifiOffIcon: React.FC<IconProps> = ({ size = 24, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M2 2l20 20" />
    <path d="M8.5 16.5a5 5 0 0 1 7 0" />
    <path d="M5 12.8a10 10 0 0 1 5.2-2.7" />
    <path d="M14.5 10.3A10 10 0 0 1 19 12.8" />
    <path d="M2 8.8a15 15 0 0 1 4.2-2.7" />
    <path d="M10.7 5.1A15 15 0 0 1 22 8.8" />
    <circle cx="12" cy="20" r="0.8" fill="currentColor" />
  </svg>
);

export const CheckCircleIcon: React.FC<IconProps> = ({ size = 24, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="12" r="9" fill="currentColor" fillOpacity="0.14" />
    <path d="M8.5 12.3l2.4 2.4 4.8-5" />
  </svg>
);

export const AlertCircleIcon: React.FC<IconProps> = ({ size = 24, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="12" r="9" fill="currentColor" fillOpacity="0.12" />
    <path d="M12 8v4.5" />
    <circle cx="12" cy="16.2" r="0.6" fill="currentColor" />
  </svg>
);

export const BluetoothIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M7 7l10 10-5 5V2l5 5L7 17" />
  </svg>
);

export const WifiIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M5 12.5a10 10 0 0 1 14 0" />
    <path d="M8.5 16a5 5 0 0 1 7 0" />
    <path d="M2 9a15 15 0 0 1 20 0" />
    <circle cx="12" cy="19.5" r="0.8" fill="currentColor" />
  </svg>
);

export const TextSizeIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M4 19l4-12 4 12" />
    <path d="M5.5 15h5" />
    <path d="M14 19l2.6-7.5L19.2 19" />
    <path d="M14.8 16.6h3.6" />
  </svg>
);

export const AlarmIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="13" r="8" />
    <path d="M12 9v4l2.5 1.8" />
    <path d="M5 3L2 6" />
    <path d="M22 6l-3-3" />
  </svg>
);

export const ImageIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="3" y="4" width="18" height="16" rx="3" />
    <circle cx="8.5" cy="9.5" r="1.5" />
    <path d="M21 16l-5-5L5 20" />
  </svg>
);

export const PhoneIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.4 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7A2 2 0 0 1 22 16.9z" />
  </svg>
);

export const CalendarIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="3" y="5" width="18" height="16" rx="2.5" />
    <path d="M16 3v4" />
    <path d="M8 3v4" />
    <path d="M3 10h18" />
  </svg>
);

export const MapPinIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M12 21s7-5.6 7-11a7 7 0 0 0-14 0c0 5.4 7 11 7 11z" />
    <circle cx="12" cy="10" r="2.5" />
  </svg>
);

export const BagIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M6 7h12l1 13H5L6 7z" />
    <path d="M9 7V5a3 3 0 0 1 6 0v2" />
  </svg>
);

export const LockIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="5" y="11" width="14" height="10" rx="2.5" />
    <path d="M8 11V7a4 4 0 0 1 8 0v4" />
  </svg>
);

export const SunIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const MoonIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z" />
  </svg>
);

export const PauseIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="6" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none" />
    <rect x="14" y="5" width="4" height="14" rx="1" fill="currentColor" stroke="none" />
  </svg>
);

export const RepeatIcon: React.FC<IconProps> = ({ size = 18, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
    <path d="M3 3v5h5" />
  </svg>
);

export const StopIcon: React.FC<IconProps> = ({ size = 16, className }) => (
  <svg {...baseProps(size, className)}>
    <rect x="5" y="5" width="14" height="14" rx="2.5" fill="currentColor" stroke="none" />
  </svg>
);

export const CloseIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M18 6L6 18M6 6l12 12" />
  </svg>
);

export const ArrowLeftIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M19 12H5M12 19l-7-7 7-7" />
  </svg>
);

export const HeartHandshakeIcon: React.FC<IconProps> = ({ size = 20, className }) => (
  <svg {...baseProps(size, className)}>
    <path d="M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.5-7 10-7 10z" fill="currentColor" fillOpacity="0.12" />
  </svg>
);
