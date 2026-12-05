interface OverlayPillProps {
  active: boolean;
  onClick: () => void;
  className?: string;
}

export function OverlayPill({ active, onClick, className = '' }: OverlayPillProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={active ? 'Close War Room sidebar' : 'Open War Room sidebar'}
      aria-pressed={active}
      className={`relative h-11 w-11 overflow-hidden rounded-full border bg-[#F5B942] p-0 shadow-lg shadow-black/70 transition-all duration-200 sm:h-12 sm:w-12 ${
        active
          ? 'scale-110 border-white ring-2 ring-white/40'
          : 'scale-100 border-black/30 hover:scale-105'
      } ${className}`}
    >
      <img
        src={active ? './wizard2.png' : './wizard1.png'}
        alt={active ? 'War Room active' : 'War Room standby'}
        draggable={false}
        className="h-full w-full select-none object-cover object-top"
      />
    </button>
  );
}
