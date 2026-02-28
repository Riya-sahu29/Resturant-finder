import { useNavigate } from "react-router-dom";

function Home() {

  const navigate = useNavigate();

  return (

    <div>

      <h1>Restaurant Finder</h1>

      <button onClick={() => navigate("/restaurants")}>
        View Restaurants
      </button>

    </div>

  );

}

export default Home;
