// File names of a syllabus often differ only at the end: on a phone they get
// two lines instead of being cut at once.

export function DocumentName({ name }: { name: string }) {
  return (
    <p title={name} className="line-clamp-2 font-medium wrap-anywhere md:line-clamp-1">
      {name}
    </p>
  )
}
