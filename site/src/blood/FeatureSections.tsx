import {BloodTabSpot, suggestTravel, useTabStrip} from "./bloodUi"
export function Tabs<T extends string>({ items, value, onChange, label }: { items: [T, string][]; value: T; onChange: (v: T) => void; label: string }) {
  const current = items.findIndex(([id]) => id === value)
  const stripRef = useTabStrip(current)
  return (
    <div className="bs-chart-tabs" role="tablist" aria-label={label} ref={stripRef}>
      {items.map(([id, text], i) => (
        <button
          key={id}
          type="button"
          role="tab"
          tabIndex={value === id ? 0 : -1} aria-selected={value === id}
          data-current={value === id ? "" : undefined}
          onClick={() => { suggestTravel(current, i); onChange(id) }}
        >
          {text}
        </button>
      ))}
      <BloodTabSpot />
    </div>
  )
}
