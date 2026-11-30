// Strategic AI Decision Engine for Las Vegas Board Game
// Personalities: Aggressive, Greedy, Tactical/Balanced

class LasVegasAI {
    chooseBestNumber(game, player, rolledDice) {
        // 현재 주사위에서 선택 가능한 숫자들 및 각 주사위 수
        const counts = {};
        rolledDice.forEach(d => {
            counts[d] = (counts[d] || 0) + 1;
        });

        const availableNumbers = Object.keys(counts).map(Number);
        if (availableNumbers.length === 1) {
            return availableNumbers[0]; // 선택지 1개면 바로 반환
        }

        const scores = {};

        availableNumbers.forEach(num => {
            const casino = game.casinos[num - 1];
            const myCount = counts[num];
            const myCurrent = casino.dice[player.id] || 0;
            const newTotal = myCurrent + myCount;

            // 카지노 상금 가치 계산
            const maxBill = casino.bills[0] || 0;
            const totalCash = casino.totalCash;
            const numBills = casino.bills.length;

            // 다른 플레이어들의 현재 주사위 수
            const opponents = game.players.filter(p => p.id !== player.id);
            const otherDice = opponents.map(p => ({
                id: p.id,
                count: casino.dice[p.id] || 0,
                cash: p.cash
            })).filter(o => o.count > 0);

            // 상대방 최대 주사위 수
            const maxOpponentDice = otherDice.length > 0 ? Math.max(...otherDice.map(o => o.count)) : 0;

            let score = 0;

            // 1. 카지노 상금 매력도 기본 점수 (1만 달러당 10점)
            score += (totalCash / 10000) * 10;
            score += (maxBill / 10000) * 15;

            // 2. 동점 상쇄(Tie Elimination) 회피 및 노림수
            let isTieWithOpponent = false;
            otherDice.forEach(o => {
                if (o.count === newTotal) {
                    isTieWithOpponent = true;
                    // 만약 상대가 현재 1등 상금을 노리고 있는데 나 때문에 상쇄된다면?
                    if (player.personality === 'aggressive' && o.cash > player.cash && maxBill >= 60000) {
                        // 고의로 1등 경쟁자를 물귀신 작전으로 동점 탈락시키는 전략!
                        score += 35;
                    } else {
                        // 일반적인 경우 동점 탈락은 손해
                        score -= 50;
                    }
                }
            });

            // 3. 1등 탈환 또는 수성 가능성
            if (newTotal > maxOpponentDice) {
                // 단독 1등 점유
                const leadMargin = newTotal - maxOpponentDice;
                score += 40 + leadMargin * 10;
            } else if (newTotal === maxOpponentDice && !isTieWithOpponent) {
                // 상대와 동점이 아닌 경우 (예: 다른 주사위가 없는 경우)
                score += 10;
            }

            // 4. 주사위 효율성 (적은 주사위로 큰 돈을 먹는 것이 고효율)
            const efficiency = totalCash / myCount;
            score += (efficiency / 10000) * 8;

            // 5. 성향별 가중치
            if (player.personality === 'greedy') {
                // 잭팟: 무조건 가장 큰 1등 지폐($80K~$90K)가 걸린 곳 선호
                if (maxBill >= 70000) score += 30;
            } else if (player.personality === 'tactical') {
                // 럭키: 빈집 털이(아무도 없는 카지노) 또는 2등 상금이라도 확실히 챙기는 전략
                if (otherDice.length === 0) score += 25;
                if (numBills >= 2 && newTotal > 0) score += 15;
            } else if (player.personality === 'aggressive') {
                // 에이스: 인간 플레이어 또는 선두 주자를 견제
                const humanDice = casino.dice[0] || 0;
                if (humanDice > 0 && newTotal > humanDice) {
                    score += 20; // 플레이어를 이기려는 경쟁심
                }
            }

            scores[num] = score;
        });

        // 최고 점수를 받은 카지노 번호 선택
        let bestNumber = availableNumbers[0];
        let highestScore = -Infinity;

        availableNumbers.forEach(num => {
            if (scores[num] > highestScore) {
                highestScore = scores[num];
                bestNumber = num;
            }
        });

        return bestNumber;
    }
}

window.aiEngine = new LasVegasAI();
