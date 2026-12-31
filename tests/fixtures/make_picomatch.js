// Regenerates picomatch.json: node tests/fixtures/make_picomatch.js > tests/fixtures/picomatch.json
// Needs `npm install --no-save picomatch@4`.
const picomatch = require('picomatch')

const patterns = [
  '**', '*', '**/*', '*.md', '**/*.md', '!**/*.md', '!docs/**', 'docs/**', 'docs/*', 'docs',
  './src/**', 'src/**', 'src/**/*.js', 'src/**/**', '**/src/**', 'a/**/b', '*/**', 'a*/**',
  '*a/**', 'a*b/**', '?/**', 'a?/**', '[ab]/**', '{src,lib}/**', '*.{js,ts}', '**/*.{yml,yaml}',
  '{a,b}*/**', 'src/{a,b}/*', '.github/**', '.github/workflows/*.yml', '.env*', '**/.*', '*.*',
  'package*.json', '**/Dockerfile', 'a/*/**', '**/**/*/**', 'file?.txt', 'v[0-9]/**', 'c+/**', 'c++/**', '**/*.c++', '**/*.*', './*.*', '!*.*', '!**/*.*', '*/*.*',
  '@scope/**', 'a b/*', 'x^$/**', '!*.md', '**/*.test.*'
]
const names = ['a', 'b', 'ab', 'ba', 'axb', 'docs', 'src', 'lib', 'x', '.github', '.env', '.env.local',
  'README.md', 'a.md', 'a.js', 'a.ts', 'b.test.js', 'ci.yml', 'package-lock.json', 'Dockerfile',
  'file1.txt', 'v1', 'c+', 'c++', 'a.', '@scope', 'a b', 'x^$', 'workflows']
const paths = new Set(names)
for (const a of names) {
  for (const b of ['a', 'b', 'README.md', 'a.js', 'ci.yml', '.env', 'x']) paths.add(`${a}/${b}`)
}
for (const p of ['src/a/b.js', 'src/b/c/d.ts', 'x/src/y', '.github/workflows/ci.yml', 'a/x/y/b',
  'docs/g/h.md', 'a/b/c']) paths.add(p)

const all = [...paths].sort()
const results = {}
for (const pattern of patterns) {
  const match = picomatch(pattern, { dot: true })
  results[pattern] = all.filter(path => match(path))
}
console.log(JSON.stringify({ picomatch: require('picomatch/package.json').version, paths: all, results }))
