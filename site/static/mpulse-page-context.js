(function configureMPulsePageContext(browserWindow) {
  var parts = String(browserWindow.location && browserWindow.location.pathname || "/")
    .split("/")
    .filter(Boolean);
  var pageGroup = "other";

  if (parts.length === 0) {
    pageGroup = "home";
  } else if (parts[0] === "blog" && parts.length === 1) {
    pageGroup = "blog";
  } else if (parts[0] === "maps") {
    if (parts.length === 1) pageGroup = "maps-index";
    else if (parts.length === 3 && parts[1] === "page") pageGroup = "maps-pagination";
    else if (parts.length === 2) pageGroup = "map-detail";
  } else if (parts[0] === "categories") {
    if (parts.length === 2) pageGroup = "category";
    else if (parts.length === 4 && parts[2] === "page") pageGroup = "category-pagination";
  }

  browserWindow.VST_MPULSE_PAGE_GROUP = pageGroup;
  browserWindow.BOOMR_mq = browserWindow.BOOMR_mq || [];
  browserWindow.BOOMR_mq.push(["addVar", "h.pg", pageGroup]);
})(window);
