import { BrowserRouter, Routes, Route } from "react-router-dom";
import Home from "./pages/Home";
import RestaurantList from "./pages/Restaurant";

function App() {

  return (
    <BrowserRouter>
      <Routes>

        <Route path="/" element={<Home />} />
        <Route path="/restaurants" element={<RestaurantList />} />

      </Routes>
    </BrowserRouter>
  );
}

export default App;
