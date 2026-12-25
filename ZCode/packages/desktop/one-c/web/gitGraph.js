// Lanes of the commit graph. A lane is a column that waits for one commit, the next parent of its line.
// The state after one page starts the next one, so the pages are drawn as a single graph.
window.gitGraph = {
  colors: 8,
  start: () => ({ lanes: [], color: 0 }),
  /**
   * Children go before their parents. Every row gets its column and the lines of its upper and lower half:
   * [column at the edge of the row, column at the middle, color]. Lines that pass by have equal columns.
   * Lines that stay to the right of the `shown` columns are left out: a thousand open branches would fill the memory.
   */
  layout(commits, state = window.gitGraph.start(), shown = Infinity) {
    const seen = ([edge, middle]) => edge < shown || middle < shown;
    const lanes = [...state.lanes];
    let { color } = state;
    const nextColor = () => color++ % window.gitGraph.colors;
    const free = () => {
      const index = lanes.indexOf(null);
      return index < 0 ? lanes.length : index;
    };
    const rows = commits.map(({ hash, parents }) => {
      const above = lanes.map((lane, i) => lane && [i, lane]).filter(Boolean);
      const own = above.filter(([, lane]) => lane.hash === hash);
      // Without a child above it is the tip of a branch and takes the first free column.
      const column = own.length ? own[0][0] : free();
      const tint = own.length ? own[0][1].color : nextColor();
      const top = above.map(([i, lane]) => [i, lane.hash === hash ? column : i, lane.color]);
      for (const [i] of own) lanes[i] = null;
      const bottom = above.filter(([, lane]) => lane.hash !== hash).map(([i, lane]) => [i, i, lane.color]);
      [...new Set(parents)].forEach((parent, order) => {
        // The first parent goes on with the line of the commit. The others join a line that already leads there.
        let target = order ? lanes.findIndex((lane) => lane?.hash === parent) : column;
        if (target < 0) target = free();
        if (!order || !lanes[target]) lanes[target] = { hash: parent, color: order ? nextColor() : tint };
        bottom.push([target, column, lanes[target].color]);
      });
      while (lanes.length && !lanes.at(-1)) lanes.pop();
      return { column, color: tint, top: top.filter(seen), bottom: bottom.filter(seen) };
    });
    return { rows, state: { lanes, color } };
  },
};
