/** Props for something to pick inside `Choices` */
export const choice = (picked: boolean, onClick: () => void) => ({ role: "radio", "aria-checked": picked, tabIndex: -1, onClick });
